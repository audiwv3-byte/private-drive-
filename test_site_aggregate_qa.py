from contextlib import contextmanager
from types import SimpleNamespace
import unittest

from flask import Flask
from pd_site_aggregate import CREATE, INCREMENT, QA_HOST, SCAN, infer_source, register, summary


class AggregateTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.add_url_rule("/", "home", lambda: "QA Home")
        app.add_url_rule("/services", "services", lambda: "QA Services")
        app.add_url_rule("/dispatch/secret", "private", lambda: "No counting here")
        self.table = False
        self.counted = []
        @contextmanager
        def db():
            yield self
        register(app, db)
        self.client = app.test_client()

    def execute(self, query, values=None):
        if query.startswith("SELECT pg_advisory"):
            return None
        if query == CREATE:
            self.table = True
        elif query == INCREMENT:
            self.counted.append(values)
        elif query.startswith("SELECT to_regclass"):
            return SimpleNamespace(fetchone=lambda: (self.table,))
        elif query == SCAN:
            return SimpleNamespace(fetchall=lambda: [("page","/","instagram",2),("link","/","instagram",1)])
        else:
            self.fail(f"unexpected statement: {query}")

    def req(self, path, method="GET", headers=None, host=QA_HOST):
        return self.client.open(path, method=method, headers=headers or {}, base_url="https://" + host)

    def test_only_coarse_dimensions_and_no_double_count_in_report(self):
        link = self.req("/qa/traffic/go/instagram")
        self.assertEqual(link.status_code,302)
        self.assertNotIn("Set-Cookie",link.headers)
        self.req(link.location)
        self.req("/?utm_source=ig&campaign=arbitrary-secret",headers={"Referer":"https://instagram.com/my-profile?q=secret"})
        self.assertEqual(self.counted,[("link","/","instagram"),("page","/","instagram"),("page","/","instagram")])
        self.assertEqual(summary(self).pages,[("Главная QA","Instagram",2)])
        self.assertEqual(summary(self).links,[("Instagram",1)])

    def test_main_domain_and_private_routes_not_counted(self):
        self.req("/?utm_source=instagram",host="privatedrive.lt")
        self.assertEqual(self.req("/qa/traffic/go/facebook",host="privatedrive.lt").status_code,404)
        self.assertEqual(self.req("/qa/traffic/go/https:%2f%2fother.example").status_code,404)
        self.req("/dispatch/secret")
        self.req("/",method="HEAD")
        self.req("/",headers={"Sec-Purpose":"prefetch"})
        self.assertEqual(self.counted,[])

    def test_only_known_social_category_and_unknown_not_claimed_as_direct(self):
        self.assertEqual(infer_source("", "https://l.facebook.com/user/something?x=y"),"facebook")
        self.assertEqual(infer_source("", "https://l.facebook.com.evil.example"),"other")
        self.assertEqual(infer_source("unknown-raw-id",""),"other")
        self.assertEqual(infer_source("",""),"other")

    def test_new_platform_links_and_referrers_are_independent(self):
        for key, host in {
            "threads":"www.threads.net", "bluesky":"bsky.app", "pinterest":"pin.it",
            "youtube":"youtu.be", "twitch":"m.twitch.tv",
        }.items():
            with self.subTest(key=key):
                response = self.req("/qa/traffic/go/" + key)
                self.assertEqual(response.status_code, 302)
                self.req(response.location)
                self.req("/services", headers={"Referer":"https://" + host + "/sample"})
                self.assertEqual(self.counted[-3:], [("link","/",key), ("page","/",key), ("page","/services",key)])
                self.assertEqual(infer_source("", f"https://{host}.example/"), "other")
