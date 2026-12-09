"""Appearance-only private test of the passenger Mini App. Never call live services."""
from __future__ import annotations

import base64
import gzip
import hmac
import os
import re
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_from_directory
from jinja2 import ChoiceLoader, DictLoader

import pd_languages

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "pd-invoice-v2.js": "pd_invoice_v2.js",
    "pd-prepayment-v3.js": "pd_prepayment_v3.js",
    "pd-trip-runtime-v4.js": "pd_trip_runtime_v4.js",
    "pd-pilot-cabinet-v4.js": "pd_pilot_cabinet_v4.js",
    "pd-admin-console-v4.js": "pd_admin_console_v4.js",
}
PHOTOS = {"private-drive-approved-design.jpeg", "private-drive-official-logo.jpeg", "private-drive-night.png"}
COOKIE = "pd_miniapp_style_qa"
PACK = ROOT / "miniapp_device_style_qa_assets"


def unpack(name: str) -> bytes:
    parts = sorted(PACK.glob(f"{name}.*.b64"))
    if not parts:
        raise RuntimeError("QA UI assets missing")
    return base64.b64decode("".join(p.read_text(encoding="ascii").strip() for p in parts), validate=True)



def create_app() -> Flask:
    app = Flask(__name__, template_folder=str(ROOT / "miniapp/templates"), static_folder=None)
    template = gzip.decompress(unpack("passenger-template")).decode("utf-8")
    app.jinja_loader = ChoiceLoader([DictLoader({"index.html":template}), app.jinja_loader])
    surface = unpack("approved-glass")
    secret = os.environ.get("PD_DEVICE_STYLE_QA_KEY", "")
    enabled = os.environ.get("PD_DEVICE_STYLE_QA") == "1" and bool(re.fullmatch(r"[a-zA-Z0-9_-]{32,100}", secret))

    def valid(value):
        return bool(enabled and isinstance(value, str) and hmac.compare_digest(value, secret))

    def has_launch_key():
        return valid(request.args.get("qa")) or valid(request.args.get("tgWebAppStartParam"))

    @app.before_request
    def limit_test_access():
        if request.path == "/" and request.method == "GET":
            from pd_transfer_order_smoke import launch_redirect
            transfer = launch_redirect()
            if transfer is not None:
                return transfer
        if request.path == "/transfer-order-qa" or request.path.startswith("/transfer-order-qa/"):
            return None  # exact QA route enforces its own launch key and signed bot identity
        if request.path == "/healthz":
            return None
        if not (valid(request.cookies.get(COOKIE)) or (request.path == "/" and has_launch_key())):
            abort(404)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            return jsonify(error="Только просмотр QA: отправка заказа, платежи и регистрация отключены."), 403

    @app.after_request
    def limit_response(response):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://telegram.org https://unpkg.com; "
            "style-src 'self' 'unsafe-inline' https://unpkg.com; "
            "img-src 'self' data: https://unpkg.com https://*.tile.openstreetmap.org; "
            "connect-src 'self'; form-action 'none'; base-uri 'none'; "
            "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"
        )
        return response

    @app.get("/healthz")
    def health():
        return jsonify(ready=enabled, mode="appearance-only"), 200 if enabled else 503

    @app.get("/")
    def home():
        rendered = pd_languages.render_index(demo_wheel=True)
        page = rendered.get_data(as_text=True)
        notice = (
            '<div role="note" style="padding:8px 12px;color:#12100a;background:#ffe187;'
            'font:700 13px system-ui;text-align:center">'
            'PRIVATE DRIVE · QA · Только проверка кнопок / Tik sąsajos testas / Visual test only</div>'
        )
        assert '<body class="pd-onboarding-active">' in page
        rendered.set_data(page.replace('<body class="pd-onboarding-active">', '<body class="pd-onboarding-active">' + notice, 1))
        if has_launch_key():
            rendered.set_cookie(COOKIE, secret, secure=True, httponly=True, samesite="None", max_age=4*3600)
        return rendered

    @app.get("/static/<filename>", endpoint="static")
    def button_surface(filename):
        if filename != "pd-glass-skin.webp":
            abort(404)
        return Response(surface, mimetype="image/webp")

    @app.get("/assets/<name>")
    def assets(name):
        if name in ASSETS:
            return send_from_directory(ROOT, ASSETS[name])
        if name in PHOTOS:
            return send_from_directory(ROOT / "miniapp/static", name)
        abort(404)

    @app.get("/privacy")
    @app.get("/legal")
    def documents():
        return pd_languages.render_document(request.path.removeprefix("/"))

    @app.get("/api/me")
    def synthetic_passenger():
        return jsonify(id=101, name="QA Passenger", first_name="QA", phone="+37060000000",
                       registered=True, admin=False, pilot_access=False, pending_reviews=[])

    @app.get("/api/orders")
    def synthetic_history():
        return jsonify(orders=[])

    @app.get("/api/invoices")
    def no_invoices():
        return jsonify(invoices=[])

    @app.get("/api/tips/options")
    def no_payment_methods():
        return jsonify(banks=[], crypto=[], reference="QA")

    @app.get("/api/pilot-info")
    def no_driver():
        return jsonify({})

    @app.get("/api/bonus")
    def no_bonus():
        return jsonify(balance=0, events=[], summary={})

    from pd_transfer_order_smoke import mount
    mount(app)

    return app


application = create_app()
