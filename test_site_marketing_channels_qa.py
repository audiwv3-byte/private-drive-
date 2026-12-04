from contextlib import contextmanager
from types import SimpleNamespace
import unittest

from flask import Flask, request
from pd_site_aggregate import QA_HOST, SCAN
from pd_site_analytics import marketing_totals, register


class ReportChannels(unittest.TestCase):
    def test_sources_are_separate_and_no_self_attribution(self):
        self.assertEqual(dict(marketing_totals([("threads", 1, 1, 0), ("bsky", 2, 0, 0),
                         ("m.youtube.com", 3, 0, 1), ("direct", 4, 0, 0), ("privatedrive.lt", 5, 0, 0)])),
                         {"Instagram":[0,0,0], "Facebook":[0,0,0], "TikTok":[0,0,0], "Google":[0,0,0],
                          "Telegram":[0,0,0], "Threads":[1,1,0], "Bluesky":[2,0,0], "Pinterest":[0,0,0],
                          "YouTube":[3,0,1], "Twitch":[0,0,0], "Сайт · прямой переход":[4,0,0],
                          "Неизвестно":[5,0,0]})

    def test_report_lists_all_channels_links_and_separates_site_totals(self):
        @contextmanager
        def db():
            yield self

        app = Flask(__name__)
        app.add_url_rule("/dispatch/login", "pd_dispatch_login", lambda:"Login")
        register(app, lambda: request.headers.get("X-Test-Role") == "dispatcher", db, aggregate_qa=True)
        client = app.test_client()
        self.assertEqual(client.get("/dispatch/marketing").status_code, 302)
        page = client.get("/dispatch/marketing", base_url="https://" + QA_HOST,
                          headers={"X-Test-Role":"dispatcher"})
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn('href="https://privatedrive.lt"', html)
        self.assertIn('Всего открытий тестового сайта: 6', html)
        self.assertIn('Всего визитов с согласием: 3', html)
        for key, name in {"threads":"Threads", "bluesky":"Bluesky", "pinterest":"Pinterest",
                          "youtube":"YouTube", "twitch":"Twitch"}.items():
            self.assertIn(f'href="/qa/traffic/go/{key}"', html)
            self.assertIn(f'>{name}</th>', html)

    def execute(self, query, values=None):
        if query.startswith("SET TRANSACTION"):
            return None
        if query.startswith("SELECT to_regclass"):
            return SimpleNamespace(fetchone=lambda: (None if "follower" in query else "present",))
        if query == SCAN:
            return SimpleNamespace(fetchall=lambda: [("page","/","threads",4),
                ("page","/services","other",2), ("link","/","threads",1)])
        if "WITH per_event AS" in query:
            return SimpleNamespace(fetchall=lambda: [("threads",1,1,0),("direct",2,0,0)])
        self.fail(f"unexpected statement {query}")
