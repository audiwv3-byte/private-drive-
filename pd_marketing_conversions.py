"""Trusted server-side QA attribution. No public conversion endpoint."""
import hmac
from datetime import datetime, timedelta, timezone

KINDS = ("passenger_registration", "driver_registration", "first_order")
REPORT_SQL = """
    SELECT source, kind, COUNT(*) FROM pd_marketing_conversions
    WHERE confirmed_at BETWEEN %s AND %s GROUP BY source, kind
"""


def record(conn, *, kind, subject_id, consented_visit, confirmed_at, attribution_key):
    """Call after confirmed events, using a server-verified visit association.

    The caller must enforce first-order eligibility and current consent. Never
    call with a client-supplied subject or source. No visit means no attribution.
    Use a dedicated, stable key; raw subject identifiers are not written.
    """
    if kind not in KINDS or not isinstance(subject_id, str) or not 1 <= len(subject_id) <= 256:
        raise ValueError("Invalid conversion kind or subject")
    if not isinstance(attribution_key, bytes) or len(attribution_key) < 32:
        raise ValueError("Missing dedicated attribution key")
    if not isinstance(confirmed_at, datetime) or confirmed_at.utcoffset() is None:
        raise ValueError("Expected timezone-aware timestamp")
    if consented_visit is None:
        return False
    if not isinstance(consented_visit, str) or len(consented_visit) != 32 or any(
        c not in "0123456789abcdef" for c in consented_visit
    ):
        raise ValueError("Invalid visit ID")
    confirmed_at = confirmed_at.astimezone(timezone.utc)
    subject_key = hmac.new(attribution_key, (kind + chr(0) + subject_id).encode(), "sha256").hexdigest()
    result = conn.execute(
        """INSERT INTO pd_marketing_conversions(kind, subject_key, source, confirmed_at)
           SELECT %s,%s,source,%s FROM pd_site_funnel
           WHERE visit=%s AND created_at BETWEEN %s AND %s
           ORDER BY created_at,page,event,source LIMIT 1
           ON CONFLICT(kind, subject_key) DO NOTHING RETURNING 1""",
        (kind, subject_key, confirmed_at, consented_visit, confirmed_at - timedelta(days=30), confirmed_at),
    ).fetchone()
    return result is not None
