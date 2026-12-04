"""In-memory pilot presence and server-side assignment for the isolated QA queue."""

from dataclasses import dataclass
from datetime import datetime, time as wall_time, timedelta, timezone
from zoneinfo import ZoneInfo
import json
import math
import time
from uuid import uuid4

from test_sync_server.pd_demo_server import DB_LOCK, DemoStore, TripError


PILOTS = ("pilot_test", "pilot_test_2")
PILOT = PILOTS[0]
ONLINE_SECONDS = 15
OFFER_SECONDS = 20
_AUTOPILOT_ACTOR = "autopilot_qa"
_DISPATCHER_ACTOR = "dispatcher_test"


@dataclass(frozen=True)
class PilotOffer:
    id: str
    pilot: str
    version: int
    deadline: float


class StagingTripStore(DemoStore):
    def __init__(self, path):
        super().__init__(path)
        self.autopilot = False
        self.pilot_poll = {}
        self.pilot_fixes = {}
        self.last_assignment = {}
        self.offers = {}
        self.offered_pilots = {}
        self.passenger_position = None
        self.last_passenger_fix = float("-inf")
        with DB_LOCK, self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS qa_source_imports (
                source TEXT NOT NULL,
                source_order_id TEXT NOT NULL,
                trip_id TEXT NOT NULL UNIQUE REFERENCES trips(id),
                payload_hash TEXT NOT NULL,
                trip_date TEXT,
                trip_time TEXT,
                PRIMARY KEY(source, source_order_id)
            )""")

            self.db.execute("""CREATE TABLE IF NOT EXISTS qa_offer_history(
                offer_id TEXT PRIMARY KEY, trip_id TEXT NOT NULL REFERENCES trips(id),
                pilot TEXT NOT NULL, offered_at TEXT NOT NULL, shown_at TEXT,
                outcome TEXT NOT NULL DEFAULT 'pending', ended_at TEXT
            )""")
            self.db.execute("""CREATE INDEX IF NOT EXISTS qa_offer_history_pilot
                ON qa_offer_history(pilot, offered_at DESC)""")
            # Pending offers are process-local. Do not treat a restart as a miss.
            self.db.execute("""UPDATE qa_offer_history SET outcome='withdrawn',ended_at=?
                WHERE outcome='pending'""", (self._timestamp(),))

    @staticmethod
    def _timestamp():
        return datetime.now(timezone.utc).isoformat()

    def _finish_offer(self, offer, outcome):
        with self.db:
            self.db.execute("""UPDATE qa_offer_history SET outcome=CASE WHEN ?='timeout'
                THEN CASE WHEN shown_at IS NULL THEN 'unconfirmed' ELSE 'missed' END
                ELSE ? END, ended_at=? WHERE offer_id=? AND outcome='pending'""",
                (outcome, outcome, self._timestamp(), offer.id))

    def _withdraw_offer(self, trip_id):
        offer = self.offers.pop(trip_id, None)
        if offer is not None:
            self._finish_offer(offer, 'withdrawn')

    def confirm_offer_shown(self, trip_id, pilot, offer_id):
        with DB_LOCK:
            self._expire_or_withdraw(time.monotonic())
            offer = self.offers.get(trip_id)
            if not offer or offer.pilot != pilot or offer.id != offer_id:
                raise TripError("offer_unavailable", 409)
            with self.db:
                self.db.execute("""UPDATE qa_offer_history SET shown_at=COALESCE(shown_at,?)
                    WHERE offer_id=? AND pilot=? AND outcome='pending'""",
                    (self._timestamp(), offer_id, pilot))

    def pilot_offer_stats(self, pilot):
        with DB_LOCK:
            self._expire_or_withdraw(time.monotonic())
            summary = dict.fromkeys(('accepted','declined','missed','unconfirmed','withdrawn'), 0)
            rows = self.db.execute("""SELECT outcome, COUNT(*) FROM qa_offer_history
                WHERE pilot=? AND outcome!='pending' GROUP BY outcome""", (pilot,))
            summary.update(dict(rows))
            events = self.db.execute("""SELECT trip_id, offered_at, shown_at, outcome, ended_at FROM qa_offer_history
                WHERE pilot=? AND outcome!='pending' ORDER BY offered_at DESC,offer_id DESC LIMIT 10""", (pilot,))
            return {'counts': summary, 'recent': [dict(e) for e in events]}

    @property
    def last_pilot_poll(self):
        return self.pilot_poll.get(PILOT, float("-inf"))

    def ping_pilot(self, pilot):
        with DB_LOCK:
            self.pilot_poll[pilot] = time.monotonic()
            self.dispatch_waiting()

    def set_pilot_position(self, pilot, position):
        with DB_LOCK:
            self.pilot_fixes[pilot] = (position, time.monotonic())
            self.dispatch_waiting()

    def set_passenger_position(self, position):
        with DB_LOCK:
            self.passenger_position = position
            self.last_passenger_fix = time.monotonic()

    def _current_pilots(self):
        now = time.monotonic()
        busy = {row["pilot"] for row in self.db.execute(
            "SELECT pilot FROM trips WHERE status IN ('assigned','approaching','underway')"
        )}
        for pilot in PILOTS:
            online = now - self.pilot_poll.get(pilot, float("-inf")) < ONLINE_SECONDS
            point, seen = self.pilot_fixes.get(pilot, (None, float("-inf")))
            yield {
                "id": pilot, "online": online, "busy": pilot in busy,
                "position": point if online and now - seen < ONLINE_SECONDS else None,
            }

    def set_autopilot(self, enabled):
        with DB_LOCK:
            if self.autopilot and not enabled:
                self._expire_or_withdraw(time.monotonic())
            self.autopilot = enabled
            if not enabled:
                for trip_id in list(self.offers):
                    self._withdraw_offer(trip_id)
                self.offered_pilots.clear()
            self.dispatch_waiting()

    def _expire_or_withdraw(self, now):
        for trip_id, offer in list(self.offers.items()):
            trip = self._get(trip_id)
            if trip["status"] != "requested" or trip["version"] != offer.version:
                self._withdraw_offer(trip_id)
            elif offer.deadline <= now:
                self._finish_offer(offer, "timeout")
                del self.offers[trip_id]

    def dispatch_waiting(self):
        with DB_LOCK:
            if not self.autopilot:
                return
            now = time.monotonic()
            self._expire_or_withdraw(now)
            reserved = {offer.pilot for offer in self.offers.values()}
            eligible = [p["id"] for p in self._current_pilots()
                        if p["online"] and not p["busy"] and p["position"] is not None
                        and p["id"] not in reserved]
            eligible.sort(key=lambda pilot: (self.last_assignment.get(pilot, float("-inf")), pilot))
            if not eligible:
                return
            waiting = self.db.execute("""
                SELECT t.id, t.version FROM trips t
                LEFT JOIN qa_source_imports i ON i.trip_id=t.id
                WHERE t.status='requested'
                  AND COALESCE(i.trip_date,'')=''
                  AND COALESCE(i.trip_time,'')=''
                ORDER BY t.created,t.id
            """).fetchall()
            for order in waiting:
                trip_id = order["id"]
                if trip_id in self.offers:
                    continue
                offered = self.offered_pilots.setdefault(trip_id, set())
                pilot = next((candidate for candidate in eligible if candidate not in offered), None)
                if pilot is None:
                    continue
                offer = PilotOffer(uuid4().hex, pilot, order["version"], now + OFFER_SECONDS)
                with self.db:
                    self.db.execute("""INSERT INTO qa_offer_history(offer_id,trip_id,pilot,offered_at)
                        VALUES (?,?,?,?)""", (offer.id, trip_id, pilot, self._timestamp()))
                self.offers[trip_id] = offer
                offered.add(pilot)
                eligible.remove(pilot)
                if not eligible:
                    break

    def pilot_offer(self, pilot):
        with DB_LOCK:
            self.dispatch_waiting()
            for trip_id, offer in self.offers.items():
                if offer.pilot == pilot:
                    trip = self._get(trip_id)
                    return {"id": offer.id, "trip_id": trip_id, "origin": trip["origin"],
                            "destination": trip["destination"],
                            "seconds_left": max(0, math.ceil(offer.deadline - time.monotonic()))}
            return None

    def respond_offer(self, trip_id, pilot, offer_id, decision):
        if decision not in ("accept", "decline") or not isinstance(offer_id, str):
            raise TripError("invalid_offer_response")
        with DB_LOCK:
            self.dispatch_waiting()
            offer = self.offers.get(trip_id)
            if not offer or offer.pilot != pilot or offer.id != offer_id:
                raise TripError("offer_unavailable", 409)
            result = None
            if decision == "accept":
                available = any(p["id"] == pilot and p["online"] and not p["busy"]
                                and p["position"] is not None for p in self._current_pilots())
                if not available:
                    self._withdraw_offer(trip_id)
                    self.dispatch_waiting()
                    raise TripError("pilot_unavailable", 409)
                result = self.assign(trip_id, pilot, offer.version, _AUTOPILOT_ACTOR)
                self.last_assignment[pilot] = time.monotonic()
                self.offered_pilots.pop(trip_id, None)
            self._finish_offer(offer, "accepted" if decision == "accept" else "declined")
            del self.offers[trip_id]
            self.dispatch_waiting()
            return result

    def assign_manually(self, trip_id, pilot, version):
        with DB_LOCK:
            if not any(p["id"] == pilot and not p["busy"] for p in self._current_pilots()):
                raise TripError("pilot_unavailable", 409)
            if any(offer.pilot == pilot and existing != trip_id
                   and offer.deadline > time.monotonic() for existing, offer in self.offers.items()):
                raise TripError("pilot_has_offer", 409)
            trip = self.assign(trip_id, pilot, version, _DISPATCHER_ACTOR)
            self.last_assignment[pilot] = time.monotonic()
            self._withdraw_offer(trip_id)
            self.offered_pilots.pop(trip_id, None)
            return trip

    def update_route(self, trip_id, passenger, data):
        origin, destination, stops = self.route_input(data)
        with DB_LOCK:
            with self.db:
                trip = self._get(trip_id)
                self._allowed(trip, "passenger", passenger)
                if type(data.get("version")) is not int or data["version"] != trip["version"]:
                    raise TripError("version_conflict", 409)
                if trip["status"] not in ("requested", "assigned", "approaching", "underway"):
                    raise TripError("route_closed", 409)
                if trip["status"] == "underway" and origin != trip["origin"]:
                    raise TripError("pickup_already_completed", 409)
                if (origin, destination, stops) == (trip["origin"], trip["destination"], trip["stops"]):
                    return trip
                version = trip["version"] + 1
                self.db.execute("""UPDATE trips SET origin=?, destination=?, stops=?, version=?
                    WHERE id=?""", (origin, destination, json.dumps(stops, ensure_ascii=False),
                                   version, trip_id))
                self._event(trip_id, passenger, trip["status"], "route_updated", version)
            self._withdraw_offer(trip_id)
            self.offered_pilots.pop(trip_id, None)
            self.dispatch_waiting()
            return self._get(trip_id)

    def mobile_events(self, trip_id, role, actor, after):
        events = self.events(trip_id, role, actor, after)
        for event in events:
            if event["actor"] == _AUTOPILOT_ACTOR:
                event["actor"] = _DISPATCHER_ACTOR
        return events

    def activity(self, period, *, now=None):
        """Only aggregate events from the isolated, temporary QA queue."""
        zone = ZoneInfo("Europe/Vilnius")
        now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        today = now.astimezone(zone).date()
        days = {"today": 1, "week": 7, "month": 30}[period]
        first_day = today - timedelta(days=days - 1)
        start = datetime.combine(first_day, wall_time.min, zone).astimezone(timezone.utc)
        hourly = period == "today"
        if hourly:
            keys = [start + timedelta(hours=i)
                    for i in range(int((now - start).total_seconds() // 3600) + 1)]
        else:
            keys = [first_day + timedelta(days=i) for i in range(days)]
        counts = {key: [0, 0] for key in keys}
        with DB_LOCK:
            rows = self.db.execute("""
                SELECT created, 0 FROM trips WHERE created >= ? AND created <= ?
                UNION ALL
                SELECT MIN(at), 1 FROM events
                    WHERE status='finished' AND event='advance' AND at >= ? AND at <= ?
                    GROUP BY trip_id
            """, (start.isoformat(), now.isoformat(), start.isoformat(), now.isoformat())).fetchall()
        for stamp, index in rows:
            at = datetime.fromisoformat(stamp).astimezone(timezone.utc)
            key = (start + timedelta(hours=int((at - start).total_seconds() // 3600))
                   if hourly else at.astimezone(zone).date())
            if key in counts:
                counts[key][index] += 1
        return {"points": [
            {"label": (key.astimezone(zone).strftime("%H:%M %Z") if hourly else key.strftime("%d.%m")),
             "orders": counts[key][0], "trips": counts[key][1]} for key in keys
        ], "completions_available": True, "has_undated_completions": False}

    def snapshot(self):
        with DB_LOCK:
            self.dispatch_waiting()
            now = time.monotonic()
            pilots = list(self._current_pilots())
            for pilot in pilots:
                pilot["has_offer"] = any(offer.pilot == pilot["id"] for offer in self.offers.values())
                pilot["offer_stats"] = self.pilot_offer_stats(pilot["id"])
            trips = self.db.execute("""
                SELECT t.id, t.origin, t.destination, t.stops, t.pilot, t.status,
                       t.paused, t.version, i.source, i.source_order_id,
                       i.trip_date, i.trip_time,
                       EXISTS(SELECT 1 FROM events e WHERE e.trip_id=t.id
                         AND e.actor=? AND e.event='assigned') AS auto_assigned
                FROM trips t LEFT JOIN qa_source_imports i ON i.trip_id=t.id
                ORDER BY t.created DESC LIMIT 50
            """, (_AUTOPILOT_ACTOR,))
            return {
                "autopilot": self.autopilot,
                "pilots": pilots,
                "pilot_online": any(p["online"] for p in pilots),
                "pilot_position": next((p["position"] for p in pilots if p["position"]), None),
                "passenger_position": self.passenger_position
                    if now - self.last_passenger_fix < ONLINE_SECONDS else None,
                "trips": [dict(row, stops=json.loads(row["stops"]),
                               awaiting_response=row["id"] in self.offers) for row in trips],
            }
