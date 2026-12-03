from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import sqlite3

from flask import Flask

from pd_site_analytics import MARKETING_REPORT_SQL, follower_totals, marketing_totals, register


def test_repeated_events_and_changed_source_are_counted_once():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE pd_site_funnel (visit, page, event, source, created_at)")
    now = datetime.now(timezone.utc)
    rows = [
        ("v1", "/", "view", "ig", now - timedelta(minutes=3)),
        ("v1", "/order-map.html", "booking", "facebook", now - timedelta(minutes=2)),
        ("v1", "/order-map.html", "telegram", "facebook", now - timedelta(minutes=1)),
        ("v2", "/", "view", "instagram.com", now),
        ("v3", "/", "view", "untrusted_label", now),
        ("old", "/", "view", "facebook", now - timedelta(days=31)),
    ]
    con.executemany("INSERT INTO pd_site_funnel VALUES (?,?,?,?,?)",
                    [(*row[:4], row[4].isoformat()) for row in rows])
    report = dict(marketing_totals(con.execute(
        MARKETING_REPORT_SQL.replace("%s", "?"), ((now - timedelta(days=30)).isoformat(),)
    ).fetchall()))
    assert report["Instagram"] == [2, 1, 1]
    assert report["Facebook"] == [0, 0, 0]
    assert report["Неизвестно"] == [1, 0, 0]


def test_anonymous_dispatch_request_does_not_open_database():
    app = Flask(__name__)
    app.add_url_rule("/dispatch/login", "pd_dispatch_login", lambda: "login")

    def denied_connection():
        raise AssertionError("Anonymous request must not connect")

    register(app, lambda: False, denied_connection)
    response = app.test_client().get("/dispatch/marketing")
    assert response.status_code == 302
    assert response.location.endswith("/dispatch/login")


def test_report_hides_raw_labels_and_marks_real_conversions_unavailable():
    app = Flask(__name__)

    class DB:
        def execute(self, query, *_):
            import types
            if query.startswith("SELECT to_regclass"):
                return types.SimpleNamespace(fetchone=lambda: (None,) if "follower" in query else ("pd_site_funnel",))
            assert query == MARKETING_REPORT_SQL
            return types.SimpleNamespace(fetchall=lambda: [("private-label", 2, 1, 0)])

    @contextmanager
    def connect():
        yield DB()

    register(app, lambda: True, connect)
    response = app.test_client().get("/dispatch/marketing")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    assert "private-label" not in body
    assert "Неизвестно" in body
    assert "Подтверждённые регистрации и первые заказы: пока не подключены." in body

def test_followers_distinguish_zero_and_missing_exact_history():
    day = date(2026, 12, 3)
    report = {name: (total, week, month, seen) for name, total, week, month, seen in follower_totals([
        ("Instagram", day, 9), ("Instagram", day - timedelta(days=7), 12),
        ("Instagram", day - timedelta(days=29), 3), ("Facebook", day, 0),
    ])}
    assert report["Instagram"] == (9, -3, None, day.isoformat())
    assert report["Facebook"] == (0, None, None, day.isoformat())
    assert report["TikTok"] == (None, None, None, None)


def test_disposable_postgres_report_and_follower_snapshot():
    import os
    from pathlib import Path
    from urllib.parse import urlsplit
    import pytest
    dsn = os.environ.get("PD_MARKETING_TEST_DSN")
    if not dsn:
        pytest.skip("Disposable PostgreSQL 18 not configured")
    target = urlsplit(dsn)
    assert (target.hostname, target.path) == ("127.0.0.1", "/private_drive_marketing_qa")
    import psycopg
    with psycopg.connect(dsn) as con:
        con.execute("CREATE TABLE pd_site_funnel (visit text, page text, event text, source text, created_at timestamptz)")
        con.execute("INSERT INTO pd_site_funnel VALUES ('fixture','/','view','instagram',NOW())")
        con.execute(Path("migrations/qa_marketing_follower_snapshots.sql").read_text())
        con.execute("INSERT INTO pd_marketing_follower_snapshots VALUES ('Instagram', CURRENT_DATE, 12)")
        assert dict(marketing_totals(con.execute(MARKETING_REPORT_SQL,
            (datetime.now(timezone.utc) - timedelta(days=30),)).fetchall()))["Instagram"] == [1, 0, 0]
        rows = con.execute("SELECT channel, observed_on, followers FROM pd_marketing_follower_snapshots").fetchall()
        assert follower_totals(rows)[0][1] == 12
        con.rollback()
