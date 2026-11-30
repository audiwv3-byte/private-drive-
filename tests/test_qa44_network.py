import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import subprocess
import threading
import time
import uuid
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPSHandler, Request, build_opener

from ops.qa.qa42_device_tls import generate
from ops.qa.qa42_local_kit import make_tls_server, prepare
from ops.qa.qa44_phone_outbox import PhoneOutbox


def test_phone_sessions_and_orders_share_one_https_origin(tmp_path):
    outbox = PhoneOutbox(tmp_path / "codes")
    password = secrets.token_urlsafe(24)
    web = tmp_path / "site"
    web.mkdir()
    (web / "index.html").write_text("QA website fixture")
    app, _, telegram_token, _ = prepare(phone_outbox=outbox, dispatcher_password=password, web_build=web)
    certs = generate("127.0.0.1", tmp_path / "tls")
    server = make_tls_server("127.0.0.1", certs / "server.pem", certs / "server.key", app, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"https://127.0.0.1:{server.server_port}"
    trust = HTTPSHandler(context=ssl.create_default_context(cafile=str(certs / "ca.pem")))
    http = build_opener(trust, HTTPCookieProcessor())

    def call(path, body=None, *, token=None, headers=None):
        headers = dict(headers or {})
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if isinstance(body, dict):
            headers["Content-Type"] = "application/json"
            body = json.dumps(body).encode()
        req = Request(origin + path, data=body, headers=headers)
        try:
            response = http.open(req, timeout=8)
        except HTTPError as exc:
            response = exc
        with response:
            data = response.read()
            return response.code, json.loads(data) if response.headers.get_content_type() == "application/json" else data

    def sign_in(phone, role):
        status, challenge = call("/native-auth/request-code", {"channel": "phone", "destination": phone})
        assert status == 202
        code_path = outbox.directory / role
        assert code_path.stat().st_mode & 0o777 == 0o600
        code = code_path.read_text().strip()
        form = {"challenge_id": challenge["challenge_id"], "code": code}
        assert call("/native-auth/verify-code", {**form, "code": f"{(int(code) + 1) % 1000000:06d}"})[0] == 401
        status, session = call("/native-auth/verify-code", form)
        assert status == 200 and session["role"] == ("pilot" if role == "pilot" else "passenger")
        assert call("/native-auth/verify-code", form)[0] == 401
        return session["user_id"], session["access_token"]

    try:
        assert call("/health") == (200, {"status": "ok", "qa_revision": "qa44",
            "sms_enabled": False, "payments_enabled": False})
        assert call("/app/") == (200, b"QA website fixture")
        status, miniapp = call("/miniapp?lang=en")
        assert status == 200 and b'lang="en"' in miniapp and b'id="pdbSend"' in miniapp
        assert call("/assets/pd-trip-runtime-v4.js")[0] == 200
        assert call("/native-orders")[0] == 401
        assert call("/native-auth/telegram/start", {})[0] == 503
        assert call("/native-auth/request-code", {"channel": "phone", "destination": "+12025550199"})[0] == 403
        uid, passenger = sign_in("+12025550101", "passenger")
        _, other = sign_in("+12025550103", "other_passenger")
        pilot_id, pilot = sign_in("+12025550102", "pilot")
        assert call("/native-auth/session", {}, token=pilot)[1]["user_id"] == pilot_id
        assert call("/native-identity/status", token=pilot) == (200, {"status": "approved"})
        assert call("/native-identity/status", token=passenger)[0] == 403
        assert call("/native-pilot-orders", token=pilot)[0] == 200
        assert call("/native-pilot-orders", token=passenger)[0] == 403
        assert call("/native-orders", token=pilot)[0] == 403
        assert call("/native-auth/sign-out", {}, token=pilot) == (200, {"signed_out": True})
        assert call("/native-auth/session", {}, token=pilot)[0] == 401
        same_pilot, new_pilot = sign_in("+12025550102", "pilot")
        assert same_pilot == pilot_id and new_pilot != pilot
        assert call("/native-identity/status", token=new_pilot) == (200, {"status": "approved"})
        same_user, second_session = sign_in("+12025550101", "passenger")
        assert same_user == uid and second_session != passenger
        assert call("/native-auth/sign-out", {}, token=second_session)[0] == 200
        assert call("/native-auth/session", {}, token=second_session)[0] == 401
        assert call("/native-auth/session", {}, token=passenger)[1]["user_id"] == uid

        payload = {"from": "Вильнюс", "to": "Алитус", "trip_date": "2030-01-01", "trip_time": "12:00"}
        orders = set()
        for platform in ("android", "ios", "website"):
            request = {**payload, "request_id": str(uuid.uuid4())}
            headers = {"X-PD-Native-Platform": platform}
            status, created = call("/native-orders", request, token=passenger, headers=headers)
            assert status == 201 and created["payment_mode"] == "disabled"
            assert call("/native-orders", request, token=passenger, headers=headers) == (200, created)
            orders.add(created["order_id"])

        fields = {"auth_date": str(int(time.time())), "user": json.dumps({"id": 101})}
        key = hmac.digest(b"WebAppData", telegram_token.encode(), hashlib.sha256)
        data = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        fields["hash"] = hmac.digest(key, data.encode(), hashlib.sha256).hex()
        telegram = {"X-Telegram-Init-Data": urlencode(fields)}
        assert call("/api/me")[0] == 401
        assert call("/api/me", headers=telegram)[1]["user_id"] == uid
        assert call("/api/register", {"phone": "+12025550103"}, headers=telegram)[0] == 403
        assert call("/api/register", {"phone": "+12025550101"}, headers=telegram)[1]["user_id"] == uid
        assert {row["order_id"] for row in call("/api/orders", headers=telegram)[1]["orders"]} == orders
        miniapp_order = {"origin": payload["from"], "destination": payload["to"],
            "trip_date": "01.01.2030", "trip_time": payload["trip_time"],
            "request_key": secrets.token_urlsafe(24)}
        status, created = call("/api/order", miniapp_order, headers=telegram)
        assert status == 200 and created["ok"] and not created["replayed"]
        assert call("/api/order", miniapp_order, headers=telegram)[1]["replayed"]
        orders.add(created["order_id"])
        if os.getenv("PD_QA44_TEST_BROWSER") == "1":
            orders.add(book_in_miniapp(origin, certs, tmp_path, telegram["X-Telegram-Init-Data"]))
        assert {row["order_id"] for row in call("/native-orders", token=passenger)[1]["orders"]} == orders
        assert call("/native-orders", token=other)[1]["orders"] == []

        status, login = call("/dispatch/login")
        assert status == 200
        csrf = re.search(rb'name="csrf" value="([^"]+)"', login)[1].decode()
        assert call("/dispatch/login", urlencode({"csrf": csrf, "password": password}).encode(),
                    headers={"Content-Type": "application/x-www-form-urlencoded"})[0] == 200
        dispatcher = call("/dispatch/orders/state")[1]["orders"]
        assert {row["id"] for row in dispatcher} == orders
        assert {row["source"] for row in dispatcher} == {"android", "ios", "website", "telegram_miniapp"}
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def book_in_miniapp(origin, certs, tmp_path, init_data):
    from playwright.sync_api import sync_playwright

    home = tmp_path / "browser-home"
    nss = home / ".pki" / "nssdb"
    nss.mkdir(parents=True)
    subprocess.run(["certutil", "-N", "--empty-password", "-d", "sql:" + str(nss)], check=True)
    subprocess.run(["certutil", "-A", "-d", "sql:" + str(nss), "-n", "QA44 CA", "-t", "C,,",
                    "-i", str(certs / "ca.pem")], check=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("PD_QA_CHROMIUM"),
                                             env={**os.environ, "HOME": str(home)})
        page = browser.new_page()
        page.add_init_script("window.Telegram={WebApp:{initData:" + json.dumps(init_data) +
                             ",ready(){},expand(){},initDataUnsafe:{}}};")
        page.route("**/*", lambda route: route.continue_()
                   if route.request.url.startswith(origin + "/") else route.abort())
        page.goto(origin + "/miniapp")
        page.wait_for_function("window.pdBootstrapDone === true")
        assert page.locator("#pdbPhone").input_value() == "+12025550101"
        page.locator("#pdbOrigin").fill("Вильнюс")
        page.locator("#pdbDest").fill("Алитус")
        page.locator("#pdbDate").fill("2030-01-02")
        page.locator("#pdbTime").fill("12:00")
        page.locator("#pdbAgree").check()
        with page.expect_response(lambda response: response.url == origin + "/api/order") as submitted:
            page.locator("#pdbSend").click()
        response = submitted.value
        assert response.status == 200
        order = response.json()
        assert order["ok"] and not order["replayed"]
        page.locator("#pdbFeedback").get_by_text(order["order_id"], exact=False).wait_for()
        browser.close()
    return order["order_id"]
