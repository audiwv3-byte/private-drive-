import os
import re
import unittest
from unittest.mock import patch
from werkzeug.security import generate_password_hash

from pd_dispatcher_staging_wsgi import create_app
from pd_dispatch_app_controls import DEFAULT, OPTIONS

URL = "/dispatch/app-controls"
PW = "qa-only-controls-fixture"
ENV = {"PD_DISPATCH_STAGING_ONLY":"1", "PD_DISPATCH_TEST_SYNC":"1",
       "PD_DISPATCH_SESSION_SECRET":"not-a-real-qa-controls-fixture-key",
       "PD_DISPATCH_ADMIN_ID":"917", "PD_DISPATCH_PASSWORD_HASH":generate_password_hash(PW)}
HEADER = {"Origin":"http://localhost"}
ROUTE = {"from":"QA Vilnius","to":"QA Kaunas"}


def field(response, name):
    return re.search(rb'name="' + name.encode() + rb'" value="([^"]+)"', response.data)[1].decode()


class ControlsTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.app = create_app()
        directory, self.store = self.app.extensions["pd_dispatch_test_sync"]
        self.addCleanup(directory.cleanup)
        self.addCleanup(self.store.close)
        self.client = self.app.test_client()
        self.other = self.app.test_client()
        csrf = field(self.client.get("/dispatch/login"), "csrf")
        self.assertEqual(self.client.post("/dispatch/login", data={"csrf":csrf, "password":PW}).status_code,302)
        page = self.client.get("/dispatch/test-sync").get_data(as_text=True)
        self.mobile = {platform:{"Authorization":"Bearer " + re.search('id="' + element + r'"[^>]+value="([a-f0-9]+)"',page)[1]}
                       for platform,element in [("android","passenger-token"),("ios","passenger-ios-token")]}

    def data(self, **overrides):
        payload = {"accepting":"1", **{f"{group}.{key}":"1" for group, labels in OPTIONS.items()
                                       for key in labels}}
        payload.update(overrides)
        return payload

    def request(self, action, changes=None, setup=None, **extra):
        setup = setup or self.client.get(URL)
        return self.client.post(URL, data={"csrf":field(setup,"csrf"),"revision":field(setup,"revision"),
            "action":action, **(changes or {}), **extra})

    def save(self, data):
        result = self.request("preview",data)
        self.assertEqual(result.status_code,200)
        return self.request("save", data, review=field(result,"review"))

    def website(self, ref, service="taxi"):
        return self.other.post("/preview/api/qa-booking", headers=HEADER,
            json={**ROUTE,"reference":ref*32,"source":"quick","service":service})

    def test_owner_gets_panel_anonymous_cannot_edit_or_read(self):
        self.assertEqual(self.other.get(URL).status_code,302)
        self.assertEqual(self.other.post(URL).status_code,401)
        self.assertEqual(self.client.post(URL,data={"action":"save"}).status_code,403)
        self.assertIn(b'/dispatch/app-controls', self.client.get('/dispatch').data)
        self.assertEqual(self.client.get(URL).headers["Cache-Control"],"private, no-store")

    def test_preview_write_rollback_and_old_order(self):
        before = self.website("a")
        self.assertEqual(before.status_code,201)
        changed = self.data(**{"channels.website":"0"})
        preview = self.request("preview",changed)
        self.assertEqual(preview.status_code,200)
        self.assertEqual(self.website("b").status_code,201)
        self.assertEqual(self.request("save",changed).status_code,409)
        self.assertEqual(self.request("save",changed,review=field(preview,"review")).status_code,303)
        self.assertEqual(self.website("c").json["error"],"orders_paused")
        self.assertEqual(self.website("a").json["trip"]["id"],before.json["trip"]["id"])
        self.assertEqual(self.website("a").json["trip"]["payment"],before.json["trip"]["payment"])
        self.assertEqual(self.client.get("/dispatch/test-sync/state").json["trips"][0]["status"],"requested")
        restore = self.request("preview_restore",restore_revision="0")
        self.assertEqual(self.request("restore",restore_revision="0",review=field(restore,"review")).status_code,303)
        self.assertEqual(self.website("c").status_code,201)
        self.assertIn("откат к 0",self.client.get(URL).get_data(as_text=True))

    def test_payment_service_and_independent_mobile_channel(self):
        cfg = self.data(**{"services.transfer":"0","channels.ios":"0","payments.paypal":"0"})
        self.assertEqual(self.save(cfg).status_code,303)
        self.assertEqual(self.website("d","transfer").json["error"],"service_unavailable")
        self.assertFalse(self.other.get("/v1/booking-controls",headers=self.mobile["ios"]).json["accepting"])
        self.assertEqual(self.other.post("/v1/trips",headers=self.mobile["ios"],json=ROUTE).json["error"],"orders_paused")
        bad = self.other.post("/v1/trips",headers=self.mobile["android"],json={**ROUTE,"payment":"PayPal"})
        self.assertEqual(bad.json["error"],"payment_unavailable")
        self.assertEqual(self.other.post("/v1/trips",headers=self.mobile["android"],json=ROUTE).status_code,201)

    def test_no_methods_and_stale_preview(self):
        old = self.client.get(URL)
        cfg = self.data(**{f"payments.{key}":"0" for key in OPTIONS["payments"]})
        self.assertEqual(self.save(cfg).status_code,303)
        self.assertEqual(self.request("preview",self.data(),setup=old).status_code,409)
        self.assertEqual(self.website("f").json["error"],"orders_paused")

    def test_no_panel_without_stage_gate(self):
        with patch.dict(os.environ,{**ENV,"PD_DISPATCH_STAGING_ONLY":"0"},clear=True):
            self.assertEqual(create_app().test_client().get(URL).status_code,404)
