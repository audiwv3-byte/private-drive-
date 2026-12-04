import time
from unittest.mock import patch
from test_passenger_dispatch_qa import PassengerToDispatcherTests


class OfferStatsTest(PassengerToDispatcherTests):
    def test_presentation_is_private_idempotent_and_required_for_a_miss(self):
        from pd_dispatch_qa_store import PILOT
        c, store = self.client, self.app.extensions["pd_dispatch_test_sync"][1]
        pilot, other, passenger = [self.bearer(r) for r in ("pilot","pilot_2","passenger")]
        now = [time.monotonic()]
        with patch("pd_dispatch_qa_store.time.monotonic", side_effect=lambda: now[0]):
            store.set_autopilot(True)
            for i, outcome in enumerate(("missed", "unconfirmed", "declined", "withdrawn", "accepted")):
                new = store.create(f"qa_fixture_{i}", {"from":f"QA {i}","to":"QA Kaunas"})
                store.ping_pilot(PILOT)
                store.set_pilot_position(PILOT,[54.69,25.28])
                offer = c.get("/v1/current", headers=pilot).json["offer"]
                self.assertEqual(offer["trip_id"], new["id"])
                address = f"/v1/trips/{new['id']}"
                event = {"offer_id":offer["id"]}
                self.assertEqual(c.post(address+"/offer-shown",headers=other,json=event).status_code,409)
                self.assertEqual(c.post(address+"/offer-shown",headers=passenger,json=event).status_code,403)
                if outcome != "unconfirmed":
                    for _ in range(2):
                        self.assertEqual(c.post(address+"/offer-shown",headers=pilot,json=event).status_code,200)
                if outcome in ("accepted","declined"):
                    decision = "accept" if outcome == "accepted" else "decline"
                    self.assertEqual(c.post(address+"/offer",headers=pilot,json={**event,"decision":decision}).status_code,200)
                elif outcome == "withdrawn":
                    store.set_autopilot(False)
                    store.offered_pilots[new["id"]] = {PILOT}
                    store.set_autopilot(True)
                else:
                    now[0] += 20
                result = c.get("/v1/pilot/offer-stats",headers=pilot).json["stats"]
                self.assertEqual(result["counts"][outcome],1)
                self.assertEqual(result["recent"][0]["trip_id"],new["id"])
                self.assertEqual(result["recent"][0]["shown_at"] is None,outcome=="unconfirmed")
                with store.db:
                    store.db.execute("UPDATE trips SET status=? WHERE id=?", ("finished",new["id"]))
            self.assertEqual(c.get("/v1/pilot/offer-stats",headers=passenger).status_code,403)
            self.assertEqual(c.get("/v1/pilot/offer-stats",headers=other).json["stats"]["recent"],[])
            board = c.get("/dispatch/test-sync/state").json
            self.assertEqual(board["pilots"][0]["offer_stats"]["counts"],result["counts"])
