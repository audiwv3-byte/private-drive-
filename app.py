"""Ephemeral PHONE DRIVER QA only. No database or external clients."""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from http import HTTPStatus

PHONE = "+12025550157"

class DriverQa:
    def __init__(self, salt, digest, valid_until, now=time.time):
        if not re.fullmatch(r"[a-f0-9]{64}", salt) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Synthetic operator enrollment required")
        self.salt, self.digest = bytes.fromhex(salt), digest
        self.valid_until, self.now = valid_until, now
        self.lock = threading.Lock()
        self.challenges, self.sessions = {}, {}
        self.request_times = []
        self.remaining = 5

    @staticmethod
    def digest_code(salt, code):
        return hashlib.pbkdf2_hmac("sha256", code.encode("ascii"), salt, 200_000).hex()

    def __call__(self, env, start):
        def reply(http_status, **data):
            data = json.dumps(data, separators=(",", ":")).encode()
            start(f"{http_status} {HTTPStatus(http_status).phrase}", [
                ("Content-Type", "application/json"), ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"), ("Content-Length", str(len(data)))])
            return [data]

        method, path = env["REQUEST_METHOD"], env["PATH_INFO"]
        if (method, path) == ("GET", "/health"):
            return reply(200, status="ok", qa="remote-driver-only", sms_enabled=False,
                         payments_enabled=False, orders_enabled=False)
        now = self.now()
        if path in {"/native-auth/request-code", "/native-auth/verify-code"} and method == "POST":
            try:
                length = int(env.get("CONTENT_LENGTH") or "0")
                if not 0 < length <= 2048:
                    return reply(400, error="invalid_payload")
                data = json.loads(env["wsgi.input"].read(length))
                if not isinstance(data, dict):
                    return reply(400, error="invalid_payload")
            except (ValueError, UnicodeError):
                return reply(400, error="invalid_payload")
            with self.lock:
                if now >= self.valid_until or self.remaining <= 0:
                    return reply(429, error="try_later")
                self.challenges = {k:v for k,v in self.challenges.items() if v > now}
                if path.endswith("request-code"):
                    if data.get("channel") != "phone" or data.get("destination") != PHONE:
                        return reply(400, error="sms_number_not_enabled")
                    self.request_times = [t for t in self.request_times if t > now - 60]
                    if len(self.request_times) >= 8 or len(self.challenges) >= 24:
                        return reply(429, error="try_later")
                    self.request_times.append(now)
                    challenge = secrets.token_urlsafe(24)
                    self.challenges[challenge] = min(now + 300, self.valid_until)
                    return reply(200, challenge_id=challenge, sms_sent=False)
                challenge, code = data.get("challenge_id"), data.get("code")
                if not isinstance(challenge,str) or not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code):
                    return reply(401, error="invalid_code")
                if self.challenges.pop(challenge, None) is None:
                    return reply(401, error="invalid_code")
                self.remaining -= 1
                if not hmac.compare_digest(self.digest, self.digest_code(self.salt, code)):
                    return reply(401, error="invalid_code")
                self.remaining = 0
                self.challenges.clear()
                token = secrets.token_urlsafe(48)
                self.sessions[token] = now + 3600
                return reply(200, verified=True, role="pilot", user_id="qa-remote-driver",
                             token_type="Bearer", access_token=token, expires_in=3600)

        known = {
            ("POST","/native-auth/session"), ("POST","/native-auth/sign-out"),
            ("GET","/native-identity/status"), ("GET","/native-pilot-availability"),
            ("GET","/native-pilot-orders"), ("GET","/native-pilot-history"),
        }
        if (method,path) not in known:
            return reply(404,error="not_enabled_in_driver_login_qa")
        auth = env.get("HTTP_AUTHORIZATION", "")
        if not re.fullmatch(r"Bearer [A-Za-z0-9_-]{64}", auth):
            return reply(401,error="unauthorized")
        token = auth[7:]
        with self.lock:
            expires = self.sessions.get(token,0)
            if int(expires-now) <= 0:
                self.sessions.pop(token,None)
                return reply(401,error="unauthorized")
            if path.endswith("sign-out"):
                self.sessions.pop(token,None)
                return reply(200,revoked=True)
            if path.endswith("/session"):
                return reply(200,verified=True,role="pilot",user_id="qa-remote-driver",
                             token_type="Bearer",expires_in=int(expires-now))
        if path == "/native-identity/status":
            return reply(200,status="approved",synthetic=True)
        if path == "/native-pilot-availability":
            return reply(200,payment_mode="disabled",online=False)
        return reply(200,payment_mode="disabled",orders=[])

def create_from_env():
    if os.environ.get("PD_REMOTE_DRIVER_QA") != "1":
        raise RuntimeError("Only an explicitly isolated synthetic QA environment is allowed")
    return DriverQa(os.environ["PD_QA_CODE_SALT"], os.environ["PD_QA_CODE_DIGEST"],
                    int(os.environ["PD_QA_ENROLL_UNTIL"]))
