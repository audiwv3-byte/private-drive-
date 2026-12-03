"""Create hosted checkouts for the isolated QA flow only."""
from base64 import b64encode
import json
import os
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class SandboxUnavailable(Exception):
    pass


class SandboxCheckoutError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _hosted_url(url, host):
    if not isinstance(url, str):
        raise SandboxCheckoutError()
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.hostname != host or parts.port not in (443, None)
                or parts.username is not None or parts.password is not None):
            raise SandboxCheckoutError()
    except ValueError:
        raise SandboxCheckoutError() from None
    return url


def _return_urls(order_id):
    return_url = os.getenv("PD_QA_PAYMENT_RETURN_URL", "")
    try:
        parts = urlsplit(return_url)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment):
            raise SandboxUnavailable()
    except ValueError:
        raise SandboxUnavailable() from None

    def route(result):
        return return_url + "?" + urlencode({"order_id": order_id, "payment": result})

    return route("returned"), route("cancelled")


def _stripe(attempt, success, cancel):
    key = os.getenv("PD_QA_STRIPE_SANDBOX_KEY", "")
    if not key.startswith(("rk_test_", "sk_test_")):
        raise SandboxUnavailable()
    try:
        from stripe import RequestsClient, StripeClient, StripeError
    except ImportError:
        raise SandboxUnavailable() from None
    try:
        client = StripeClient(key, http_client=RequestsClient(timeout=8), max_network_retries=0)
        session = client.checkout.sessions.create({
            "mode": "payment",
            "line_items": [{"quantity": 1, "price_data": {
                "currency": "eur", "unit_amount": attempt["amount_cents"],
                "product_data": {"name": "PRIVATE DRIVE · QA"},
            }}],
            "client_reference_id": attempt["order_id"],
            "metadata": {"order_id": attempt["order_id"], "attempt_id": attempt["attempt_id"]},
            "success_url": success,
            "cancel_url": cancel,
        }, options={"idempotency_key": "pd-qa-" + attempt["attempt_id"]})
    except StripeError:
        raise SandboxCheckoutError() from None
    identifier = session.get("id")
    if (session.get("livemode") is not False or not isinstance(identifier, str)
            or not identifier.startswith("cs_test_") or session.get("mode") != "payment"
            or session.get("amount_total") != attempt["amount_cents"] or session.get("currency") != "eur"
            or session.get("client_reference_id") != attempt["order_id"]
            or (session.get("metadata") or {}).get("attempt_id") != attempt["attempt_id"]):
        raise SandboxCheckoutError()
    return identifier, _hosted_url(session.get("url"), "checkout.stripe.com")


def _paypal_request(path, body, headers):
    request = Request("https://api-m.sandbox.paypal.com" + path, data=body, headers=headers)
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            payload = response.read(65537)
        if len(payload) > 65536:
            raise SandboxCheckoutError()
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise SandboxCheckoutError()
        return data
    except (OSError, URLError, ValueError):
        raise SandboxCheckoutError() from None


def _paypal(attempt, success, cancel):
    app_id = os.getenv("PD_QA_PAYPAL_SANDBOX_CLIENT_ID", "")
    secret = os.getenv("PD_QA_PAYPAL_SANDBOX_SECRET", "")
    if not app_id or not secret:
        raise SandboxUnavailable()
    credentials = b64encode((app_id + ":" + secret).encode()).decode("ascii")
    token = _paypal_request("/v1/oauth2/token", b"grant_type=client_credentials", {
        "Authorization": "Basic " + credentials,
        "Content-Type": "application/x-www-form-urlencoded",
    }).get("access_token")
    if not isinstance(token, str) or not token or any(char.isspace() for char in token):
        raise SandboxCheckoutError()
    euros, cents = divmod(attempt["amount_cents"], 100)
    body = {
        "intent": "CAPTURE",
        "purchase_units": [{
            "reference_id": attempt["order_id"],
            "custom_id": attempt["attempt_id"],
            "amount": {"currency_code": "EUR", "value": f"{euros}.{cents:02d}"},
        }],
        "payment_source": {"paypal": {"experience_context": {
            "shipping_preference": "NO_SHIPPING", "user_action": "PAY_NOW",
            "return_url": success, "cancel_url": cancel,
        }}},
    }
    order = _paypal_request("/v2/checkout/orders", json.dumps(body).encode(), {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "PayPal-Request-Id": attempt["attempt_id"],
    })
    identifier = order.get("id")
    if (not isinstance(identifier, str) or not identifier.isalnum() or not 1 <= len(identifier) <= 64
            or order.get("status") not in ("CREATED", "PAYER_ACTION_REQUIRED")):
        raise SandboxCheckoutError()
    links = order.get("links")
    if not isinstance(links, list):
        raise SandboxCheckoutError()
    for link in links:
        if isinstance(link, dict) and link.get("rel") in ("payer-action", "approve"):
            return identifier, _hosted_url(link.get("href"), "www.sandbox.paypal.com")
    raise SandboxCheckoutError()


def create_checkout(attempt):
    success, cancel = _return_urls(attempt["order_id"])
    if attempt["provider"] == "stripe":
        return _stripe(attempt, success, cancel)
    if attempt["provider"] == "paypal":
        return _paypal(attempt, success, cancel)
    raise SandboxCheckoutError()
