import os
import re
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from werkzeug.security import generate_password_hash

from pd_dispatcher_staging_wsgi import create_app
from pd_site_analytics import register as register_analytics
from flask import Flask

PASSWORD = "synthetic-dashboard-login"
ENV = {
    "PD_DISPATCH_STAGING_ONLY": "1",
    "PD_DISPATCH_SESSION_SECRET": "isolated-staging-dashboard-test-secret",
    "PD_DISPATCH_PASSWORD_HASH": generate_password_hash(PASSWORD),
    "PD_DISPATCH_ADMIN_ID": "999",
    "PD_DISPATCH_PERSISTENT_QUEUE": "1",
    "PD_DISPATCH_ORDERS_DATABASE_URL": "postgresql://test@localhost/private_drive_test",
    "PD_DISPATCH_ORDERS_INGEST_SECRET": "test-stage-ingestion-key-only000000000",
}

class StageDashboardTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.client = create_app().test_client()

    def login(self):
        csrf = re.search(rb'name="csrf" value="([^"]+)"', self.client.get('/dispatch/login').data)[1].decode()
        self.assertEqual(self.client.post('/dispatch/login', data={'csrf':csrf,'password':PASSWORD}).status_code,302)

    def test_graph_is_protected_and_validates_period_before_connecting(self):
        with patch('psycopg.connect', side_effect=AssertionError('unexpected DB read')):
            self.assertEqual(self.client.get('/dispatch/orders/activity').status_code,401)
            self.login()
            self.assertEqual(self.client.get('/dispatch/orders/activity?period=bad').status_code,400)

    def test_map_contains_graph_and_never_uses_demo_revenue(self):
        self.login()
        response = self.client.get('/dispatch/map')
        self.assertEqual(response.status_code,200)
        page = response.get_data(as_text=True)
        for text in ['pdActivityChart', 'data-stat-filter="active"', 'Нет данных:', 'pilotShortTurn']:
            self.assertIn(text,page)
        self.assertNotIn('demoRevenueCents',page)

    def test_graph_distinguishes_unavailable_completion_from_zero(self):
        self.login()
        for has_time in [False, True]:
            query_order = []
            class DB:
                def execute(self, q, args=None):
                    query_order.append(q)
                    if 'current_database' in q:
                        return SimpleNamespace(fetchone=lambda:('private_drive_test',))
                    if 'information_schema' in q or 'status=' in q:
                        return SimpleNamespace(fetchone=lambda:(has_time,))
                    if 'generate_series' in q:
                        assert ('SELECT finished_at' in q) == has_time
                        return SimpleNamespace(fetchall=lambda:[('10:00',3,0)])
            @contextmanager
            def db():
                yield DB()
            with patch('psycopg.connect',side_effect=lambda *a,**k:db()):
                result = self.client.get('/dispatch/orders/activity')
            self.assertEqual(result.status_code, 200)
            self.assertEqual(query_order[0], 'SET TRANSACTION READ ONLY')
            self.assertEqual(result.json['points'][0]['trips'], 0 if has_time else None)
            self.assertEqual(result.json['completions_available'], has_time)

    def test_marketing_requires_login_before_database_access(self):
        app = Flask(__name__)
        app.add_url_rule('/dispatch/login','pd_dispatch_login',lambda:'login')
        register_analytics(app, lambda: False, lambda: self.fail('unexpected DB read'))
        self.assertEqual(app.test_client().get('/dispatch/marketing').status_code, 302)

class StageTestQueueActivityTest(unittest.TestCase):
    def test_isolated_order_assign_finish_and_graph(self):
        from pd_dispatch_qa_store import PILOT
        with patch.dict(os.environ, {**ENV, "PD_DISPATCH_TEST_SYNC": "1"}, clear=True):
            app = create_app()
            directory, store = app.extensions["pd_dispatch_test_sync"]
            self.addCleanup(directory.cleanup)
            self.addCleanup(store.close)
            client = app.test_client()
            self.assertEqual(client.get("/dispatch/test-sync/activity").status_code, 401)
            csrf = re.search(rb'name="csrf" value="([^"]+)"', client.get("/dispatch/login").data)[1].decode()
            self.assertEqual(client.post("/dispatch/login", data={"csrf": csrf, "password": PASSWORD}).status_code, 302)
            page = client.get("/dispatch/map?queue=test").get_data(as_text=True)
            csrf = re.search(r'csrf:\s*"([^"]+)"', page)[1]
            self.assertIn("Динамика тестовых заказов и поездок", page)
            self.assertIn("/dispatch/test-sync/activity", page)
            self.assertEqual(client.get("/dispatch/test-sync/activity?period=bad").status_code, 400)
            trip = store.create("synthetic_passenger", {"from": "Synthetic Vilnius", "to": "Synthetic Kaunas"})
            store.ping_pilot(PILOT)
            assigned = client.post("/dispatch/test-sync/assign", data={
               "trip_id": trip["id"], "version": trip["version"], "pilot": PILOT, "csrf": csrf,
            })
            self.assertEqual(assigned.status_code, 200, assigned.get_data(as_text=True))
            self.assertEqual(assigned.json["trip"]["id"], trip["id"])
            self.assertEqual(store.current("pilot", PILOT)["id"], trip["id"])
            for version in (2, 3, 4):
                store.advance(trip["id"], PILOT, version, "advance")
            self.assertEqual(store.current("passenger", "synthetic_passenger")["status"], "finished")
            for period, length in (("week", 7), ("month", 30)):
                points = client.get("/dispatch/test-sync/activity?period=" + period).json["points"]
                self.assertEqual(len(points), length)
                self.assertEqual(sum(p["orders"] for p in points), 1)
                self.assertEqual(sum(p["trips"] for p in points), 1)

if __name__ == '__main__':
    unittest.main()
