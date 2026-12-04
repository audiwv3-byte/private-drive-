"""Coarse anonymous daily counters for the isolated server-rendered QA site."""
import re
from typing import NamedTuple
from threading import Lock
from urllib.parse import urlsplit

from flask import abort, redirect, request

CHANNELS = {
    "instagram": ("Instagram", {"ig"}, {"instagram.com", "www.instagram.com", "l.instagram.com"}),
    "facebook": ("Facebook", {"fb"}, {"facebook.com", "www.facebook.com", "m.facebook.com", "l.facebook.com", "lm.facebook.com"}),
    "tiktok": ("TikTok", {"tt"}, {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"}),
    "google": ("Google", {"google_business", "google_maps"}, {"google.com", "www.google.com", "google.lt", "www.google.lt", "maps.google.com", "maps.app.goo.gl"}),
    "telegram": ("Telegram", {"tg"}, {"t.me", "telegram.org", "web.telegram.org"}),
    "threads": ("Threads", set(), {"threads.com", "www.threads.com", "l.threads.com", "threads.net", "www.threads.net", "l.threads.net"}),
    "bluesky": ("Bluesky", {"bsky"}, {"bsky.app", "www.bsky.app"}),
    "pinterest": ("Pinterest", {"pin"}, {"pinterest.com", "www.pinterest.com", "pin.it", "pinterest.co.uk", "www.pinterest.co.uk"}),
    "youtube": ("YouTube", {"yt"}, {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}),
    "twitch": ("Twitch", set(), {"twitch.tv", "www.twitch.tv", "m.twitch.tv"}),
}
SOURCES = {key: label for key, (label, _, _) in CHANNELS.items()} | {"other": "Другие / не указан"}
ALIASES = {alias: key for key, (_, aliases, _) in CHANNELS.items() for alias in aliases}
HOSTS = {host: key for key, (_, _, hosts) in CHANNELS.items() for host in hosts}
PAGES = {"/": "Главная QA", "/services": "Услуги QA"}
QA_HOST = "private-drive-dispatcher-staging.onrender.com"
CREATE = """CREATE TABLE IF NOT EXISTS pd_qa_traffic_totals (
  day date NOT NULL, kind text NOT NULL CHECK (kind IN ('page','link')),
  page text NOT NULL, source text NOT NULL, total bigint NOT NULL CHECK (total >= 0),
  PRIMARY KEY(day,kind,page,source))"""
INCREMENT = """INSERT INTO pd_qa_traffic_totals(day,kind,page,source,total)
VALUES ((now() AT TIME ZONE 'Europe/Vilnius')::date,%s,%s,%s,1)
ON CONFLICT(day,kind,page,source) DO UPDATE SET total=pd_qa_traffic_totals.total+1"""
SCAN = """SELECT kind,page,source,sum(total) FROM pd_qa_traffic_totals
WHERE day BETWEEN (now() AT TIME ZONE 'Europe/Vilnius')::date - 29
  AND (now() AT TIME ZONE 'Europe/Vilnius')::date
GROUP BY kind,page,source ORDER BY kind,page,source"""


class Summary(NamedTuple):
    pages: list
    links: list


def infer_source(tag, referrer):
    if tag:
        tag = tag.strip().lower()
        tag = ALIASES.get(tag, tag)
        return tag if tag in SOURCES else "other"
    try:
        host = (urlsplit(referrer).hostname or "").lower()
    except ValueError:
        host = ""
    return HOSTS.get(host, "other")


def summary(connection):
    if not connection.execute("SELECT to_regclass('pd_qa_traffic_totals')").fetchone()[0]:
        return Summary([], [])
    pages, links = [], []
    for kind, path, source, total in connection.execute(SCAN).fetchall():
        if source not in SOURCES:
            continue
        if kind == "page" and path in PAGES:
            pages.append((PAGES[path], SOURCES[source], total))
        if kind == "link" and path == "/":
            links.append((SOURCES[source], total))
    return Summary(pages, links)


def register(app, connect):
    # This application is the QA front end only. A live site is not silently
    # redirected here, and traffic to the actual static order map is not inferred.
    schema_lock = Lock()
    schema_ready = False

    def qa_host():
        return request.host.split(":", 1)[0].lower() == QA_HOST

    def schema():
        nonlocal schema_ready
        if schema_ready:
            return
        with schema_lock:
            if schema_ready:
                return
            with connect() as db:
                db.execute("SELECT pg_advisory_xact_lock(192784221, 26)")
                if not db.execute("SELECT to_regclass('pd_qa_traffic_totals')").fetchone()[0]:
                    db.execute(CREATE)
            schema_ready = True

    def increment(kind, path, source):
        try:
            schema()
            with connect() as db:
                db.execute(INCREMENT, (kind, path, source))
        except Exception as exc:
            app.logger.warning("Aggregate analytics unavailable (%s)", type(exc).__name__)

    @app.after_request
    def tally_page(response):
        if (qa_host() and request.method == "GET" and request.path in PAGES and response.status_code == 200
                and response.mimetype == "text/html"):
            purpose = request.headers.get("Sec-Purpose", request.headers.get("Purpose", ""))
            destination = request.headers.get("Sec-Fetch-Dest", "")
            if not re.search(r"prefetch|prerender", purpose, re.IGNORECASE) and destination in ("", "document"):
                category = infer_source(request.args.get("utm_source", ""), request.referrer or "")
                increment("page", request.path, category)
        return response

    @app.get("/qa/traffic/go/<source>")
    def pd_qa_traffic_link(source):
        if not qa_host() or source not in SOURCES or source == "other":
            abort(404)
        purpose = request.headers.get("Sec-Purpose", request.headers.get("Purpose", ""))
        if request.method == "GET" and not re.search(r"prefetch|prerender", purpose, re.IGNORECASE):
            increment("link", "/", source)
        response = redirect("/?utm_source=" + source + "#quick-order", code=302)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response
