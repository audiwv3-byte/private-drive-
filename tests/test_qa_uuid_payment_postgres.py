"""Integration with PostgreSQL 16 from the isolated QA local kit."""
from concurrent.futures import ThreadPoolExecutor
import os
import time
from uuid import uuid4

import psycopg
import pytest
from werkzeug.test import Client

from ops.qa.qa42_local_kit import prepare

TEST_DSN = "postgresql://postgres:isolated-test@127.0.0.1:5432/private_drive_test"

pytestmark = pytest.mark.skipif(
    os.environ.get("PD_QA_UUID_PAYMENT_PREPARE") != "1",
    reason="This test requires an isolated, empty PostgreSQL QA database",
)


def test_native_payment_prepare_serializes_concurrent_requests(monkeypatch):
    app, tokens, _, _ = prepare()
    client = Client(app)
    owner = {"Authorization": f"Bearer {tokens['passenger']}"}

    def book(destination="Аэропорт Вильнюса"):
        response = client.post("/native-orders", headers=owner, json={
            "request_id": str(uuid4()),
            "from": "Вильнюс",
            "to": destination,
            "trip_date": "2027-01-03",
            "trip_time": "12:30",
            "details": {"payment_method": "card"},
        })
        assert response.status_code == 201, response.json
        return response.json["order_id"]

    def assign(order_id):
        # Seed the same assignment rows that the dispatcher normally creates.
        with psycopg.connect(TEST_DSN) as db:
            db.execute("""
                INSERT INTO public.pd_native_order_assignments
                    (order_id, pilot_user_id, assigned_by) VALUES (%s, 'qa39-pilot', '201')
            """, (order_id,))
            db.execute("UPDATE public.pd_dispatch_orders SET status='assigned' WHERE id=%s", (order_id,))

    def submit(order_id, provider):
        response = Client(app).post("/native-orders/payment/" + order_id,
                                    headers=owner, json={"provider": provider})
        return response.status_code, response.json

    def send_while_locked(order_id, providers):
        # Both remote transactions must actually wait on the order lock.
        with ThreadPoolExecutor(max_workers=2) as pool:
            with psycopg.connect(TEST_DSN) as locker:
                locker.execute("SELECT id FROM public.pd_dispatch_orders WHERE id=%s FOR UPDATE",
                               (order_id,))
                pending = [pool.submit(submit, order_id, provider) for provider in providers]
                deadline = time.monotonic() + 2.5
                with psycopg.connect(TEST_DSN, autocommit=True) as observer:
                    while True:
                        count = observer.execute("""
                            SELECT count(*) FROM pg_stat_activity
                            WHERE usename='qa39_cabin_api' AND state='active'
                              AND wait_event_type='Lock'
                              AND query LIKE '%pd_qa_native_payment_prepare%'
                        """).fetchone()[0]
                        if count == 2:
                            break
                        assert time.monotonic() < deadline, "Both payment requests must overlap"
                        time.sleep(0.02)
            return [future.result(timeout=5) for future in pending]

    order = book()
    path = "/native-orders/payment/" + order
    assert client.get(path, headers=owner).json["state"] == "not_started"
    assert client.get(path, headers={
        "Authorization": f"Bearer {tokens['other_passenger']}",
    }).status_code == 404
    assert submit(order, "stripe") == (409, {"error": "assignment_required"})
    assign(order)

    same = send_while_locked(order, ("stripe", "stripe"))
    assert sorted(code for code, _ in same) == [200, 201], same
    first, second = [data for _, data in same]
    assert first["attempt_id"] == second["attempt_id"]
    assert first["amount_cents"] == second["amount_cents"] == 4000
    assert first["state"] == second["state"] == "prepared"
    assert first["payment_mode"] == second["payment_mode"] == "disabled"
    assert "checkout_url" not in first

    import pd_qa_payment_sandbox
    monkeypatch.setenv("PD_QA_UUID_PROVIDER_CHECKOUT", "1")
    mocked_calls = []

    def sandbox(attempt):
        mocked_calls.append(attempt["attempt_id"])
        return "cs_test_checkout_qa", "https://checkout.stripe.com/c/pay/cs_test_checkout_qa"

    monkeypatch.setattr(pd_qa_payment_sandbox, "create_checkout", sandbox)
    checkout_path = path + "/checkout"
    opened = client.post(checkout_path, headers=owner, json={"provider": "stripe"})
    assert opened.status_code == 200 and opened.json["state"] == "checkout_created", opened.json
    assert opened.json["attempt_id"] == first["attempt_id"]
    assert client.post(checkout_path, headers=owner, json={"provider": "stripe"}).json == opened.json
    assert mocked_calls == [first["attempt_id"]]
    assert "checkout_url" not in client.get(path, headers=owner).json

    another = book()
    assign(another)
    different = send_while_locked(another, ("stripe", "paypal"))
    assert sorted(code for code, _ in different) == [201, 409], different
    loser = next(data for code, data in different if code == 409)
    winner = next(data for code, data in different if code == 201)
    assert loser == {"error": "attempt_in_progress"}
    assert client.get("/native-orders/payment/" + another, headers=owner).json["attempt_id"] == winner["attempt_id"]

    custom = book(destination="Адрес без фиксированного тарифа")
    assign(custom)
    assert submit(custom, "paypal") == (409, {"error": "fixed_online_quote_required"})

    with psycopg.connect(TEST_DSN) as db:
        attempts = db.execute("""
            SELECT order_id::text, attempt_id::text FROM public.pd_qa_native_payment_attempts
        """).fetchall()
    assert dict(attempts) == {order: first["attempt_id"], another: winner["attempt_id"]}
