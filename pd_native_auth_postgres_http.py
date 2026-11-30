"""PostgreSQL-backed, isolated native phone sign-in test WSGI application.

This is NOT mounted in the production PRIVATE DRIVE site. Real messages require
PD_NATIVE_SMS_LIVE=YES and TWILIO_VERIFY_ENABLED=true and provider credentials.
Only hashes of access tokens are persisted; never log database URLs or tokens.
"""
import hashlib
import json
import os
import secrets
import time

import psycopg

from pd_native_auth import native_phone_role_resolver, normalize_destination
from pd_twilio_verify import VerifyError, start_verification, check_verification

TTL = 300
COOLDOWN = 60
MAX_ATTEMPTS = 5
SESSION_TTL = 30 * 86400
MAX_BODY = 2048


def initialize_database(database_url):
    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS native_twilio_challenges (
                id TEXT PRIMARY KEY, phone TEXT NOT NULL,
                created_at BIGINT NOT NULL, expires_at BIGINT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0, consumed_at BIGINT
            )""")
            cur.execute("""CREATE INDEX IF NOT EXISTS native_twilio_phone_created
                ON native_twilio_challenges(phone, created_at DESC)""")
            cur.execute("""CREATE TABLE IF NOT EXISTS native_auth_users (
                id TEXT PRIMARY KEY, channel TEXT NOT NULL,
                destination TEXT NOT NULL, created_at BIGINT NOT NULL,
                UNIQUE(channel, destination)
            )""")
            cur.execute("""CREATE TABLE IF NOT EXISTS native_auth_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES native_auth_users(id),
                created_at BIGINT NOT NULL, expires_at BIGINT NOT NULL,
                revoked_at BIGINT
            )""")
            cur.execute("""CREATE INDEX IF NOT EXISTS native_sessions_user
                ON native_auth_sessions(user_id)""")
            cur.execute("""CREATE TABLE IF NOT EXISTS native_auth_roles (
                user_id TEXT PRIMARY KEY REFERENCES native_auth_users(id),
                role TEXT NOT NULL CHECK(role IN ('passenger','pilot','admin'))
            )""")
            cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS native_auth_one_admin
                ON native_auth_roles(role) WHERE role='admin'""")


def read_json(environ):
    length = int(environ.get("CONTENT_LENGTH", "0"))
    if length < 1 or length > MAX_BODY or not environ.get(
            "CONTENT_TYPE", "").lower().startswith("application/json"):
        raise ValueError("Invalid request content")
    payload = json.loads(environ["wsgi.input"].read(length).decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Expected object")
    return payload


def get_phone_account(cur, phone, now):
    uid = secrets.token_urlsafe(24)
    cur.execute("""INSERT INTO native_auth_users
        (id,channel,destination,created_at) VALUES (%s,'phone',%s,%s)
        ON CONFLICT(channel,destination) DO NOTHING""", (uid, phone, now))
    cur.execute("""SELECT id FROM native_auth_users
        WHERE channel='phone' AND destination=%s""", (phone,))
    return cur.fetchone()[0]


def issue_session(cur, uid, now):
    cur.execute("SELECT role FROM native_auth_roles WHERE user_id=%s", (uid,))
    stored_role = cur.fetchone()
    token = secrets.token_urlsafe(48)
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    cur.execute("""INSERT INTO native_auth_sessions
        (token_hash,user_id,created_at,expires_at)
        VALUES (%s,%s,%s,%s)""", (digest, uid, now, now + SESSION_TTL))
    return {
        "verified": True, "role": stored_role[0] if stored_role else "passenger",
        "user_id": uid, "access_token": token, "token_type": "Bearer",
        "expires_in": SESSION_TTL,
    }


def reply(start_response, status, payload):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    start_response(status, [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
    ])
    return [body]

def make_app(database_url, *, admin_phone=None, dispatcher_phone=None, pilot_phone=None,
             live=False, sms_test_phone=None, telegram_oidc=None,
             start_sms=None, check_sms=None, clock=None, synthetic_sms=None):
    if not database_url or not database_url.startswith(("postgresql://", "postgres://")):
        raise ValueError("A private PostgreSQL DATABASE_URL is required")
    role_for_phone = native_phone_role_resolver(
        admin_phone=admin_phone, dispatcher_phone=dispatcher_phone, pilot_phone=pilot_phone)
    if sms_test_phone is not None:
        sms_test_phone = normalize_destination("phone", sms_test_phone)
    if live:
        if not (start_sms and check_sms):
            start_sms = start_sms or start_verification
            check_sms = check_sms or check_verification
    if synthetic_sms is not None:
        if live or telegram_oidc is not None or os.getenv("PD_QA42_LOCAL") != "YES" or (
                os.getenv("PD_NATIVE_SMS_LIVE") != "NO"):
            raise ValueError("Synthetic verification requires the isolated local kit")
        start_sms, check_sms = synthetic_sms.start, synthetic_sms.check
    clock = clock or time.time
    initialize_database(database_url)

    telegram = None
    if telegram_oidc is not None:
        from pd_native_telegram_oidc import make_telegram_routes
        telegram = make_telegram_routes(
            database_url, telegram_oidc, reply=reply, read_json=read_json,
            clock=clock, get_phone_account=get_phone_account, issue_session=issue_session)

    def app(environ, start_response):
        route = environ.get("PATH_INFO", "")
        method = environ.get("REQUEST_METHOD", "")
        if route.startswith("/native-auth/telegram/"):
            if telegram is not None:
                return telegram(environ, start_response)
            return reply(start_response, "503 Service Unavailable", {"error": "telegram_disabled"})
        if method == "GET" and route == "/health":
            return reply(start_response, "200 OK", {"status": "ok", "sms_enabled": live})
        if method == "POST" and route in ("/native-auth/session", "/native-auth/sign-out"):
            return session_request(database_url, environ, start_response, route, int(clock()))
        if method != "POST" or route not in (
                "/native-auth/request-code", "/native-auth/verify-code"):
            return reply(start_response, "404 Not Found", {"error": "not_found"})
        if not live and synthetic_sms is None:
            return reply(start_response, "503 Service Unavailable",
                         {"error": "sms_disabled"})
        try:
            payload = read_json(environ)
        except (TypeError, ValueError, KeyError, UnicodeError):
            return reply(start_response, "400 Bad Request", {"error": "invalid_request"})

        now = int(clock())
        if route.endswith("/request-code"):
            if payload.get("channel") != "phone":
                return reply(start_response, "400 Bad Request", {"error": "phone_only"})
            try:
                phone = normalize_destination("phone", payload["destination"])
            except (KeyError, ValueError, TypeError):
                return reply(start_response, "400 Bad Request", {"error": "invalid_phone"})
            if sms_test_phone is not None and phone != sms_test_phone:
                return reply(start_response, "403 Forbidden", {"error": "sms_number_not_enabled"})
            if synthetic_sms is not None and phone not in synthetic_sms.phones:
                return reply(start_response, "403 Forbidden", {"error": "sms_number_not_enabled"})
            try:
                with psycopg.connect(database_url) as conn:
                    with conn.cursor() as cur:
                        # Lock all requests for a phone across processes, not just one worker.
                        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (phone,))
                        cur.execute("""SELECT created_at,consumed_at FROM native_twilio_challenges
                            WHERE phone=%s ORDER BY created_at DESC,consumed_at DESC NULLS FIRST LIMIT 1""", (phone,))
                        recent = cur.fetchone()
                        if recent and recent[0] > now - COOLDOWN and (
                                synthetic_sms is None or not recent[1]):
                            return reply(start_response, "429 Too Many Requests",
                                         {"error": "try_later"})
                        if synthetic_sms is not None:
                            cur.execute("""UPDATE native_twilio_challenges SET consumed_at=%s
                                WHERE phone=%s AND consumed_at IS NULL""", (now, phone))
                        try:
                            start_sms(phone, env=os.environ)
                        except (VerifyError, ValueError):
                            if synthetic_sms is not None:
                                conn.rollback()
                            return reply(start_response, "503 Service Unavailable",
                                         {"error": "sms_unavailable"})
                        challenge_id = secrets.token_urlsafe(32)
                        cur.execute("""INSERT INTO native_twilio_challenges
                            (id,phone,created_at,expires_at) VALUES (%s,%s,%s,%s)""",
                            (challenge_id, phone, now, now + TTL))
                return reply(start_response, "202 Accepted", {
                    "challenge_id": challenge_id, "expires_in": TTL,
                    "resend_after": COOLDOWN})
            except psycopg.Error:
                return reply(start_response, "503 Service Unavailable",
                             {"error": "database_unavailable"})

        challenge_id, code = payload.get("challenge_id"), payload.get("code")
        if not isinstance(challenge_id, str) or len(challenge_id) > 128 or not (
                isinstance(code, str) and code.isascii()
                and code.isdigit() and 4 <= len(code) <= 10):
            return reply(start_response, "400 Bad Request", {"error": "invalid_request"})
        try:
            with psycopg.connect(database_url) as conn:
                with conn.cursor() as cur:
                    cur.execute("""SELECT phone,expires_at,attempts,consumed_at
                        FROM native_twilio_challenges WHERE id=%s FOR UPDATE""",
                        (challenge_id,))
                    row = cur.fetchone()
                    if not row or row[1] <= now or row[2] >= MAX_ATTEMPTS or row[3] is not None:
                        return reply(start_response, "401 Unauthorized",
                                     {"error": "invalid_or_expired_code"})
                    phone = row[0]
                    if sms_test_phone is not None and phone != sms_test_phone:
                        return reply(start_response, "403 Forbidden", {"error": "sms_number_not_enabled"})
                    # Count attempts even when the provider rejects or times out.
                    cur.execute("""UPDATE native_twilio_challenges
                        SET attempts=attempts+1 WHERE id=%s""", (challenge_id,))
                    try:
                        approved = check_sms(phone, code, env=os.environ)
                    except (VerifyError, ValueError):
                        return reply(start_response, "503 Service Unavailable",
                                     {"error": "sms_unavailable"})
                    if not approved:
                        return reply(start_response, "401 Unauthorized",
                                     {"error": "invalid_or_expired_code"})
                    cur.execute("""UPDATE native_twilio_challenges
                        SET consumed_at=%s WHERE id=%s""", (now, challenge_id))
                    uid = get_phone_account(cur, phone, now)
                    session = issue_session(cur, uid, now)
            return reply(start_response, "200 OK", session)
        except psycopg.Error:
            return reply(start_response, "503 Service Unavailable",
                         {"error": "database_unavailable"})

    return app


def session_request(database_url, environ, start_response, route, now):
    auth = environ.get("HTTP_AUTHORIZATION", "")
    if not auth.startswith("Bearer ") or not 40 <= len(auth[7:]) <= 256:
        return reply(start_response, "401 Unauthorized", {"error": "invalid_session"})
    digest = hashlib.sha256(auth[7:].encode("utf-8")).hexdigest()
    try:
        with psycopg.connect(database_url) as conn:
            if os.getenv("PD_NATIVE_SESSION_FUNCTIONS") == "1":
                if os.getenv("PD_DISPATCH_STAGING_ONLY") != "1" or os.getenv("PD_PAYMENT_MODE") != "disabled":
                    return reply(start_response, "503 Service Unavailable", {"error": "session_functions_disabled"})
                if route == "/native-auth/sign-out":
                    conn.execute("SELECT public.pd_revoke_current_session(%s,%s)", (digest, now))
                    return reply(start_response, "200 OK", {"signed_out": True})
                row = conn.execute("SELECT user_id,server_role,expires_at FROM public.pd_validate_native_session(%s,%s)", (digest, now)).fetchone()
            else:
                if route == "/native-auth/sign-out":
                    conn.execute("""UPDATE native_auth_sessions SET revoked_at=%s
                        WHERE token_hash=%s AND revoked_at IS NULL""", (now, digest))
                    return reply(start_response, "200 OK", {"signed_out": True})
                row = conn.execute("""SELECT s.user_id, COALESCE(r.role,'passenger'), s.expires_at
                    FROM native_auth_sessions s LEFT JOIN native_auth_roles r ON r.user_id=s.user_id
                    WHERE s.token_hash=%s AND s.expires_at>%s AND s.revoked_at IS NULL""",
                    (digest, now)).fetchone()
            if row is None:
                return reply(start_response, "401 Unauthorized", {"error": "invalid_session"})
            return reply(start_response, "200 OK", {
                "verified": True, "user_id": row[0], "role": row[1],
                "token_type": "Bearer", "expires_in": row[2] - now,
            })
    except psycopg.Error:
        return reply(start_response, "503 Service Unavailable", {"error": "database_unavailable"})
