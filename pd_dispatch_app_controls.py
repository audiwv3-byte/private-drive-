"""Access controls for new orders in the isolated dispatcher QA queue only."""
import json
from datetime import datetime, timezone

from flask import abort, redirect, render_template, request, url_for
from itsdangerous import BadData, URLSafeTimedSerializer
from test_sync_server.pd_demo_server import DB_LOCK, TripError

OPTIONS = {
    "channels": {"android": "Android / прежний мобильный QA-вход", "ios": "iOS · отдельный QA-вход",
                 "website": "Тестовый сайт", "telegram": "Тестовый Telegram"},
    "services": {"taxi": "Такси / поездка", "transfer": "Трансфер", "preorder": "Предзаказ",
                 "delivery": "Доставка", "jumpstart": "Запуск автомобиля", "sober_driver": "Трезвый водитель"},
    "payments": {"card": "Карта", "paypal": "PayPal", "crypto": "Криптовалюта"},
}
PAYMENTS = {"Карта": "card", "PayPal": "paypal", "Криптовалюта": "crypto"}
DEFAULT = {"accepting": True, **{group: dict.fromkeys(labels, True)
                                for group, labels in OPTIONS.items()}}


class Controls:
    def __init__(self, store):
        self.db = store.db
        with DB_LOCK, self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS qa_app_controls_log (
                revision INTEGER PRIMARY KEY,
                settings TEXT NOT NULL, changed_at TEXT NOT NULL,
                actor TEXT NOT NULL, restored_from INTEGER)""")
            self.db.execute(
                "INSERT OR IGNORE INTO qa_app_controls_log VALUES (0, ?, ?, 'Начальные настройки', NULL)",
                (json.dumps(DEFAULT), datetime.now(timezone.utc).isoformat()))

    def current(self):
        with DB_LOCK:
            row = self.db.execute(
                "SELECT revision, settings FROM qa_app_controls_log ORDER BY revision DESC LIMIT 1").fetchone()
            return row[0], json.loads(row[1])

    def history(self, limit=30):
        with DB_LOCK:
            rows = self.db.execute("""SELECT revision, settings, changed_at, actor, restored_from
                FROM qa_app_controls_log ORDER BY revision DESC LIMIT ?""", (limit,)).fetchall()
            return [{"revision": r[0], "settings": json.loads(r[1]), "at": r[2], "actor": r[3],
                     "restored_from": r[4]} for r in rows]

    def at(self, revision):
        with DB_LOCK:
            row = self.db.execute("SELECT settings FROM qa_app_controls_log WHERE revision=?",
                                  (revision,)).fetchone()
            return json.loads(row[0]) if row else None

    def change(self, expected, settings, actor, restored_from=None):
        with DB_LOCK, self.db:
            current, old = self.current()
            if current != expected:
                return None
            if old == settings:
                return current
            self.db.execute("INSERT INTO qa_app_controls_log VALUES (?, ?, ?, ?, ?)",
                            (current + 1, json.dumps(settings), datetime.now(timezone.utc).isoformat(),
                             actor, restored_from))
            return current + 1

    def verify_new(self, channel, service, payment):
        _, data = self.current()
        if not isinstance(service, str) or service not in OPTIONS["services"]:
            raise TripError("invalid_service")
        if not isinstance(payment, str) or payment not in PAYMENTS:
            raise TripError("payment_unavailable", 409)
        # Website and Telegram currently offer only simulated card payments. The
        # remaining methods are available only in the isolated mobile QA flow.
        methods = OPTIONS["payments"] if channel in ("android", "ios") else ("card",)
        if not data["accepting"] or not data["channels"][channel]:
            raise TripError("orders_paused", 409)
        if not data["services"][service]:
            raise TripError("service_unavailable", 409)
        if not any(data["payments"][method] for method in methods):
            raise TripError("orders_paused", 409)
        if PAYMENTS[payment] not in methods or not data["payments"][PAYMENTS[payment]]:
            raise TripError("payment_unavailable", 409)


def register_panel(app, policy, authorized, valid_csrf, csrf, actor):
    signed_preview = URLSafeTimedSerializer(app.secret_key, salt="pd-qa-app-controls")

    def reviewed(revision, values, restore):
        stamp = [revision, values, restore]
        try:
            return signed_preview.loads(request.form.get("review", ""), max_age=600) == stamp
        except BadData:
            return False

    def checked():
        return {"accepting": request.form.get("accepting") == "1", **{
            group: {key: request.form.get(f"{group}.{key}") == "1" for key in labels}
            for group, labels in OPTIONS.items()
        }}

    def number(key):
        raw = request.form.get(key, "")
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 9:
            abort(400)
        return int(raw)

    def changes(old, new):
        rows = []
        if old["accepting"] != new["accepting"]:
            rows.append(("Приём новых заказов", new["accepting"]))
        for group, labels in OPTIONS.items():
            for key, label in labels.items():
                if old[group][key] != new[group][key]:
                    rows.append((label, new[group][key]))
        return rows

    @app.after_request
    def headers(response):
        if request.path == "/dispatch/app-controls":
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
            response.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'unsafe-inline'; "
                                                            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        return response

    @app.route("/dispatch/app-controls", methods=["GET", "POST"])
    def pd_dispatch_app_controls():
        if not authorized():
            return redirect(url_for("pd_dispatch_login")) if request.method == "GET" else ("", 401)
        revision, current = policy.current()
        proposed, restore, error, status = None, None, "", 200
        if request.method == "POST":
            if request.content_length is None or request.content_length > 4096:
                abort(400)
            if not valid_csrf():
                abort(403)
            action = request.form.get("action")
            if action not in ("preview", "preview_restore", "save", "restore"):
                abort(400)
            if number("revision") != revision:
                error, status = "Другой диспетчер уже сохранил настройки. Проверь актуальную версию.", 409
            else:
                if action in ("preview_restore", "restore"):
                    restore = number("restore_revision")
                    proposed = policy.at(restore)
                    if proposed is None:
                        abort(404)
                else:
                    proposed = checked()
                if action in ("save", "restore"):
                    if not reviewed(revision, proposed, restore):
                        abort(409)
                    new_revision = policy.change(revision, proposed, actor, restore)
                    if new_revision is not None:
                        return redirect(url_for("pd_dispatch_app_controls", saved=1), code=303)
                    revision, current = policy.current()
                    proposed = None
                    error, status = "Настройки уже изменились. Проверь актуальную версию.", 409
        history = policy.history()
        for row in history:
            previous = policy.at(row["revision"] - 1) if row["revision"] else None
            row["changes"] = changes(previous, row["settings"]) if previous else []
        return render_template("pd_dispatch_app_controls.html", options=OPTIONS, current=current,
            revision=revision, csrf=csrf(), history=history, proposed=proposed, restore=restore,
            diff=changes(current, proposed) if proposed is not None else [], error=error,
            review=signed_preview.dumps([revision, proposed, restore]) if proposed is not None else "",
            saved=request.args.get("saved") == "1"), status
