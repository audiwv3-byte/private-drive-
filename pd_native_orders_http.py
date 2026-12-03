"""Isolated authenticated passenger order API; no payment provider imports."""
import hashlib
import json
import os
import time
import uuid

import psycopg
from pd_dispatch_persistent import validated_order, fingerprint
from pd_native_order_quote import validated_details
from pd_native_auth_postgres_session_lifecycle import _digest

def _prepare_payment(db, environ, order_ref, digest, observed_at, reply, *, checkout=False):
    provider = None
    try:
        order_id = str(uuid.UUID(order_ref))
        if environ["REQUEST_METHOD"] == "POST":
            length = int(environ.get("CONTENT_LENGTH", "0"))
            if not 0 < length <= 256 or environ.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
                raise ValueError()
            raw = environ["wsgi.input"].read(length)
            data = json.loads(raw)
            if len(raw) != length or not isinstance(data, dict) or set(data) != {"provider"}:
                raise ValueError()
            provider = data["provider"]
            if provider not in ("stripe", "paypal"):
                raise ValueError()
    except (ValueError, KeyError, TypeError):
        return reply("400 Bad Request", {"error": "invalid_payment_request"})

    result = db.execute(
        "SELECT public.pd_qa_native_payment_prepare(%s,%s::uuid,%s,%s)",
        (digest, order_id, provider, observed_at),
    ).fetchone()[0]
    if "error" in result:
        codes = {
            "invalid_session": "401 Unauthorized",
            "passenger_required": "403 Forbidden",
            "order_not_found": "404 Not Found",
            "invalid_provider": "400 Bad Request",
        }
        return reply(codes.get(result["error"], "409 Conflict"), result)
    if checkout:
        return _open_sandbox_checkout(db, result, digest, observed_at, reply)
    for field in ("checkout_id", "checkout_url", "checkout_window_open"):
        result.pop(field, None)
    return reply("201 Created" if result.get("created") else "200 OK", result)


def _open_sandbox_checkout(db, attempt, digest, observed_at, reply):
    from pd_qa_payment_sandbox import SandboxCheckoutError, SandboxUnavailable, create_checkout

    if not attempt.get("checkout_id"):
        if not attempt.get("checkout_window_open"):
            return reply("409 Conflict", {"error": "sandbox_checkout_window_closed"})
        # The attempt UUID survives a timeout or crash and is reused with the provider.
        db.commit()
        try:
            checkout_id, checkout_url = create_checkout(attempt)
        except SandboxUnavailable:
            return reply("503 Service Unavailable", {"error": "sandbox_not_configured"})
        except SandboxCheckoutError:
            return reply("502 Bad Gateway", {"error": "sandbox_checkout_unavailable"})
        stored = db.execute(
            "SELECT public.pd_qa_native_payment_bind_checkout(%s,%s::uuid,%s::uuid,%s,%s,%s)",
            (digest, attempt["order_id"], attempt["attempt_id"], checkout_id, checkout_url, observed_at),
        ).fetchone()[0]
        if "error" in stored:
            return reply("409 Conflict", stored)
        attempt.update(stored)
    return reply("200 OK", {
        "order_id": attempt["order_id"], "attempt_id": attempt["attempt_id"],
        "provider": attempt["provider"], "amount_cents": attempt["amount_cents"],
        "currency": attempt["currency"], "state": "checkout_created",
        "checkout_url": attempt["checkout_url"], "payment_mode": "sandbox",
    })


def make_orders_app(next_app, database_url, *, clock=time.time, qa_booking=False):
    def app(environ, start_response):
        path = environ.get("PATH_INFO", "")
        invoice = qa_booking and path.startswith("/native-orders/invoice/")
        payment_prefix = "/native-orders/payment/"
        payment = qa_booking and path.startswith(payment_prefix)
        checkout = payment and path.endswith("/checkout")
        if path != "/native-orders" and not invoice and not payment:
            return next_app(environ, start_response)

        def reply(code, data):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            start_response(code, [("Content-Type", "application/json; charset=utf-8"),
                ("Cache-Control", "no-store"), ("Content-Length", str(len(body)))])
            return [body]

        if (os.getenv("PD_NATIVE_SMS_ISOLATED") != "YES"
                or os.getenv("PD_DISPATCH_STAGING_ONLY") != "1"
                or os.getenv("PD_PAYMENT_MODE") != "disabled"
                or os.getenv("PD_DISPATCH_PERSISTENT_QUEUE") != "1"
                or os.getenv("PD_DISPATCH_ORDERS_DATABASE_URL") != database_url):
            return reply("503 Service Unavailable", {"error":"orders_disabled"})
        method = environ.get("REQUEST_METHOD")
        if payment and (os.getenv("PD_QA_UUID_PAYMENT_PREPARE") != "1"
                        or os.getenv("PD_NATIVE_SMS_LIVE") != "NO"):
            return reply("503 Service Unavailable", {"error": "payment_preparation_disabled"})
        if checkout and (os.getenv("PD_QA_UUID_PROVIDER_CHECKOUT") != "1"
                         or os.getenv("PD_QA42_LOCAL") != "YES"):
            return reply("503 Service Unavailable", {"error": "sandbox_checkout_disabled"})
        methods = (("GET",) if invoice else ("POST",) if checkout else
                   ("GET", "POST") if payment else ("GET", "POST", "PATCH"))
        if method not in methods:
            return reply("405 Method Not Allowed", {"error":"method_not_allowed"})
        auth = environ.get("HTTP_AUTHORIZATION", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        digest = _digest(token)
        if not digest or any(c.isspace() for c in token):
            return reply("401 Unauthorized", {"error":"invalid_session"})
        try:
            with psycopg.connect(database_url, connect_timeout=4,
                                 options="-c statement_timeout=4000") as db:
                if payment:
                    order_ref = path[len(payment_prefix):]
                    if checkout:
                        order_ref = order_ref.removesuffix("/checkout")
                    return _prepare_payment(db, environ, order_ref, digest, int(clock()), reply,
                                            checkout=checkout)
                session = db.execute(
                    "SELECT user_id,server_role FROM public.pd_validate_native_session(%s,%s)",
                    (digest, int(clock()))).fetchone()
                if not session:
                    return reply("401 Unauthorized", {"error":"invalid_session"})
                uid, role = session
                if role != "passenger":
                    return reply("403 Forbidden", {"error":"passenger_required"})
                if invoice:
                    from ops.qa.qa43_native_invoice import invoice_response
                    return invoice_response(db, path.rsplit("/", 1)[-1], uid, environ, start_response)
                # Explicit migration is required; no runtime schema changes.
                if method == "GET":
                    # Existing read-only deployments may only have the original history grant.
                    quotes_readable = db.execute("""SELECT has_table_privilege(
                        to_regclass('public.pd_native_order_quotes'), 'SELECT')""").fetchone()[0]
                    if not quotes_readable:
                        rows = db.execute("""SELECT o.id,o.origin,o.destination,o.trip_date,o.trip_time,o.status
                            FROM public.pd_dispatch_orders o JOIN public.pd_native_order_owners n ON n.order_id=o.id
                            WHERE n.user_id=%s ORDER BY o.created_at DESC LIMIT 100""", (uid,)).fetchall()
                        return reply("200 OK", {"payment_mode":"disabled","orders":[
                            dict(zip(("order_id","from","to","trip_date","trip_time","status"),
                                     (str(r[0]), *r[1:]))) for r in rows]})
                    rows = db.execute("""SELECT o.id,o.origin,o.destination,o.trip_date,
                        o.trip_time,o.status,q.details,q.quoted_total_cents,q.quote_required
                        FROM public.pd_dispatch_orders o
                        JOIN public.pd_native_order_owners n ON n.order_id=o.id
                        LEFT JOIN public.pd_native_order_quotes q ON q.order_id=o.id
                        WHERE n.user_id=%s ORDER BY o.created_at DESC LIMIT 100""",
                        (uid,)).fetchall()
                    return reply("200 OK", {"payment_mode":"disabled","orders":[
                        {"order_id":str(r[0]),"from":r[1],"to":r[2],
                         "trip_date":r[3],"trip_time":r[4],"status":r[5],
                         "details":r[6],"quoted_total_cents":r[7],
                         "quote_required":r[8] if r[8] is not None else True,
                         "currency":"EUR"} for r in rows]})
                if method == "PATCH":
                    # Only the order owner may cancel; never invent a local
                    # cancellation or overwrite an underway/completed trip.
                    try:
                        length = int(environ.get("CONTENT_LENGTH", "0"))
                        if (not 0 < length <= 512
                                or environ.get("CONTENT_TYPE", "").split(";")[0] != "application/json"):
                            raise ValueError()
                        payload = json.loads(environ["wsgi.input"].read(length))
                        if not isinstance(payload, dict) or set(payload) != {"order_id", "action"}:
                            raise ValueError()
                        if payload["action"] != "cancel":
                            raise ValueError()
                        order_id = str(uuid.UUID(payload["order_id"]))
                    except (ValueError, TypeError, KeyError, AttributeError):
                        return reply("400 Bad Request", {"error": "invalid_cancel"})
                    cancelled = db.execute("""
                        UPDATE public.pd_dispatch_orders AS o SET status='cancelled'
                        FROM public.pd_native_order_owners AS n
                        WHERE o.id=%s AND n.order_id=o.id AND n.user_id=%s
                          AND o.status IN ('requested', 'assigned', 'approaching')
                        RETURNING o.id, o.status
                    """, (order_id, uid)).fetchone()
                    if not cancelled:
                        current = db.execute("""
                            SELECT o.status FROM public.pd_dispatch_orders AS o
                            JOIN public.pd_native_order_owners AS n ON n.order_id=o.id
                            WHERE o.id=%s AND n.user_id=%s
                        """, (order_id, uid)).fetchone()
                        if not current:
                            return reply("404 Not Found", {"error": "order_not_found"})
                        if current[0] != "cancelled":
                            return reply("409 Conflict", {"error": "cannot_cancel_active_trip"})
                    db.commit()
                    return reply("200 OK", {"order_id": order_id,
                        "status": "cancelled", "payment_mode": "disabled"})
                try:
                    length = int(environ.get("CONTENT_LENGTH", "0"))
                    if not 0 < length <= 8192 or environ.get("CONTENT_TYPE","").split(";")[0] != "application/json":
                        raise ValueError()
                    data = json.loads(environ["wsgi.input"].read(length))
                    required = {"request_id","from","to","trip_date","trip_time"}
                    if not isinstance(data, dict) or not required.issubset(data) or (
                            set(data) - required - {"details"}):
                        raise ValueError()
                    request_id = str(uuid.UUID(data.pop("request_id")))
                    submitted_details = data.pop("details", None)
                    scoped = hashlib.sha256((str(uid)+":"+request_id).encode()).hexdigest()
                    source = environ.get("HTTP_X_PD_NATIVE_PLATFORM", "android")
                    if source not in ("android", "ios") and not (qa_booking and source == "website"):
                        raise ValueError("invalid native platform")
                    # Platform is client-reported metadata, never an authorization claim.
                    values = validated_order(dict(data, source=source, source_order_id=scoped))
                    quote = (validated_details(submitted_details, origin=data["from"],
                                               destination=data["to"], qa_booking=qa_booking)
                             if submitted_details is not None else None)
                except (ValueError, TypeError, KeyError, AttributeError):
                    return reply("400 Bad Request", {"error":"invalid_order"})
                source, original, origin, destination, date, clock_time = values
                # Bind quote-relevant inputs to the idempotency fingerprint.
                # Existing five-field callers keep the previous fingerprint.
                details = None if quote is None else {
                    key: quote[key] for key in ("ride_type", "round_trip", "extras",
                                                "preferences", "payment_method") if key in quote
                }
                has_payment = details is not None and "payment_method" in details
                fp = fingerprint(values) if quote is None else fingerprint([
                    *values, details if has_payment else quote,
                ])
                total = quote["quoted_total_cents"] if quote is not None else None
                quote_required = quote["quote_required"] if quote is not None else True
                order_id = str(uuid.uuid4())
                # Legacy bank selections remain readable and replayable.
                # New bank-transfer orders must not enter the QA queue.
                bank_transfer = has_payment and details["payment_method"] == "bank"
                inserted = None if bank_transfer else db.execute("""INSERT INTO public.pd_dispatch_orders
                    (id,source,source_order_id,fingerprint,origin,destination,trip_date,trip_time)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT(source,source_order_id) DO NOTHING RETURNING id""",
                    (order_id,source,original,fp,origin,destination,date,clock_time)).fetchone()
                if inserted:
                    db.execute("INSERT INTO public.pd_native_order_owners(order_id,user_id) VALUES (%s,%s)",
                               (order_id,uid))
                    if quote is not None:
                        db.execute("""INSERT INTO public.pd_native_order_quotes
                            (order_id,details,quoted_total_cents,quote_required)
                            VALUES (%s,%s::jsonb,%s,%s)""",
                            (order_id, json.dumps(details, ensure_ascii=False), total, quote_required))
                    status = "requested"
                else:
                    existing = db.execute("""SELECT o.id,o.fingerprint,o.status
                        FROM public.pd_dispatch_orders o JOIN public.pd_native_order_owners n ON n.order_id=o.id
                        WHERE o.source=%s AND o.source_order_id=%s AND n.user_id=%s""",
                        (source,original,uid)).fetchone()
                    if bank_transfer and not existing:
                        return reply("422 Unprocessable Entity", {"error":"payment_method_unavailable"})
                    if not existing or existing[1] != fp:
                        return reply("409 Conflict", {"error":"request_conflict"})
                    order_id, status = str(existing[0]), existing[2]
                    if has_payment:
                        total, quote_required = db.execute("""
                            SELECT quoted_total_cents, quote_required
                            FROM public.pd_native_order_quotes WHERE order_id=%s
                        """, (order_id,)).fetchone()
            return reply("201 Created" if inserted else "200 OK",
                         {"order_id":order_id,"status":status,"payment_mode":"disabled",
                          "quoted_total_cents":total, "quote_required":quote_required,
                          "currency":"EUR"})
        except psycopg.Error:
            return reply("503 Service Unavailable", {"error":"storage_unavailable"})
    return app
