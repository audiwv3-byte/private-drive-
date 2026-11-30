"""Verify the configured HTTPS API before producing network QA packages."""
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check(origin):
    uri = urlsplit(origin)
    host = uri.hostname or ""
    if (uri.scheme != "https" or not host or uri.username is not None or uri.port not in (None, 443)
            or uri.path not in ("", "/") or "?" in origin or "#" in origin
            or any(char.isspace() for char in origin)
            or host.rstrip(".").endswith(".invalid")
            or host.rstrip(".") == "wilsonpark.pythonanywhere.com"):
        raise ValueError("PD_QA44_HTTPS_ORIGIN must be the approved QA HTTPS origin on port 443")

    opener = build_opener(NoRedirect())
    base = origin.rstrip("/")
    with opener.open(base + "/health", timeout=15) as response:
        health = json.loads(response.read(4096))
    if not isinstance(health, dict) or health.get("qa_revision") != "qa44" or (
            health.get("status") != "ok" or health.get("sms_enabled") is not False
            or health.get("payments_enabled") is not False):
        raise ValueError("The server must report QA44 with SMS and payments disabled")
    try:
        opener.open(base + "/native-orders", timeout=15).close()
    except HTTPError as exc:
        with exc:
            if exc.code == 401 and json.loads(exc.read(4096)) == {"error": "invalid_session"}:
                return
            raise ValueError(f"Expected a mounted and protected /native-orders, got HTTP {exc.code}") from None
    raise ValueError("Expected /native-orders to require a session")


if __name__ == "__main__":
    try:
        check(sys.argv[1])
    except (ValueError, URLError, TimeoutError) as exc:
        raise SystemExit(f"QA44 server check failed: {exc}") from None
    print("QA44 HTTPS verified; SMS and payments disabled; /native-orders requires a session")
