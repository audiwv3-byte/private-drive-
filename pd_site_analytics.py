"""Consent-based, first-party website funnel for the dispatcher workspace."""
import re
from datetime import datetime, timedelta, timezone
from threading import Lock

from flask import Response, abort, redirect, render_template_string, request, url_for

from pd_site_aggregate import CHANNELS, SOURCES

ORIGIN = "https://privatedrive.lt"
PAGES = {"/", "/services.html", "/directions.html", "/order-map.html", "/documents.html"}
EVENTS = {"view", "booking", "telegram"}
LABEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}")
VISIT = re.compile(r"[0-9a-f]{32}")
REPORT = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Воронка сайта — PRIVATE DRIVE</title>
<link rel="stylesheet" href="/assets/pd-black-gold.css">
<style>body{background:#14110d;color:#fff2d7;font:16px system-ui;padding:1rem}
main{max-width:1000px;margin:auto}a{color:#edcc86}
table{border-collapse:collapse;width:100%}th,td{padding:.55rem;text-align:left;border-bottom:1px solid #6e563b}
.wide{overflow:auto}li{margin:.5rem 0}</style>
<main><a href="/dispatch">← Диспетчерская</a><h1>Воронка сайта за 30 дней</h1>
<p>Учитываются визиты с согласием на аналитику. Открытие Telegram — переход, а не подтверждённый заказ.</p>
<ul><li>Визиты: {{ totals[0] }}</li><li>Просмотры страниц: {{ totals[1] }}</li>
<li>Открыли форму заказа: {{ totals[2] }}</li><li>Перешли в Telegram: {{ totals[3] }}</li></ul>
<h2>Источники и кампании</h2><div class="wide"><table>
<thead><tr><th>Источник</th><th>Кампания</th><th>Визиты</th></tr></thead>
<tbody>{% for row in sources %}<tr><td>{{ row[0] }}</td><td>{{ row[1] or '—' }}</td><td>{{ row[2] }}</td></tr>{% endfor %}</tbody>
</table></div><h2>Последние переходы</h2><div class="wide"><table>
<thead><tr><th>Время (UTC)</th><th>Визит</th><th>Страница</th><th>Действие</th></tr></thead>
<tbody>{% for row in steps %}<tr><td>{{ row[0].strftime('%d.%m %H:%M') }}</td><td>{{ row[1][:8] }}</td><td>{{ row[2] }}</td><td>{{ labels[row[3]] }}</td></tr>{% endfor %}</tbody>
</table></div></main></html>"""


MARKETING_REPORT = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Маркетинг — PRIVATE DRIVE</title>
<link rel="stylesheet" href="/assets/pd-black-gold.css">
<style>body{background:#14110d;color:#fff2d7;font:16px system-ui;padding:1rem}
main{max-width:1000px;margin:auto}a{color:#edcc86}
table{width:100%;border-collapse:collapse}th,td{padding:.55rem;border-bottom:1px solid #6e563b;text-align:left}
.wide{overflow:auto}</style>
<main><a href="/dispatch">← Диспетчерская</a><h1>Маркетинг за 30 дней</h1>
<p>Рабочий сайт: <a href="{{ site_url }}">privatedrive.lt</a>. Его визиты показаны отдельно ниже, когда посетитель согласился на аналитику.</p>
{% if aggregate is not none %}
<h2>Автоматический счётчик · только тестовый сайт</h2>
<p>Это открытия страниц и переходы по тестовым ссылкам, не уникальные люди. Эти цифры не складываются с визитами по согласию и не описывают рабочий privatedrive.lt.</p>
<p>Всего открытий тестового сайта: {{ qa_total }}. Открытия страниц и переходы по ссылкам не складываются.</p>
<div class="wide"><table><thead><tr><th>Источник</th><th>Открытия тестового сайта</th><th>Переходы по ссылке</th><th>Ссылка для проверки</th></tr></thead><tbody>
{% for label, opens, clicks, link in qa_channels %}<tr><th scope="row">{{ label }}</th>
<td>{{ opens }}</td><td>{{ clicks if link else '—' }}</td>
<td>{% if link %}<a href="{{ link }}">Тестовая ссылка</a>{% else %}—{% endif %}</td></tr>{% endfor %}
</tbody></table></div>
{% endif %}
<h2>Визиты по согласию</h2>
<p>Только визиты сайта с согласием на аналитику. Один визит относится к первому зафиксированному источнику в отчётном окне.</p>
{% if not available %}<p>Данные о переходах пока не поступали.</p>{% endif %}
<p>Всего визитов с согласием: {{ site_visits if available else 'Нет данных' }}.</p>
<div class="wide"><table><thead><tr><th>Источник</th><th>Визиты</th>
<th>Открыли форму</th><th>Перешли в Telegram</th></tr></thead><tbody>
{% for label, totals in channels %}<tr><th scope="row">{{ label }}</th>
{% for total in totals %}<td>{{ total }}</td>{% endfor %}</tr>{% endfor %}
</tbody></table></div>
<p>Подтверждённые регистрации и первые заказы: пока не подключены.</p>
<h2>Подписчики</h2><p>Динамика доступна только при наличии снимков за обе даты.</p>
<div class="wide"><table><thead><tr><th>Источник</th><th>Подписчики</th>
<th>За 7 дней</th><th>За 30 дней</th><th>Дата снимка</th></tr></thead><tbody>
{% for label, total, week, month, day in followers %}
<tr><th scope="row">{{ label }}</th><td>{{ total if total is not none else 'Нет данных' }}</td>
<td>{{ '%+d'|format(week) if week is not none else 'Нет данных' }}</td>
<td>{{ '%+d'|format(month) if month is not none else 'Нет данных' }}</td>
<td>{{ day if day else '—' }}</td></tr>{% endfor %}
</tbody></table></div>
<p>Расходы и показы из рекламных кабинетов: пока не подключены.</p>
</main></html>"""

MARKETING_CHANNELS = tuple(
    (label, {key} | aliases | hosts)
    for key, (label, aliases, hosts) in CHANNELS.items()
) + (("Сайт · прямой переход", {"direct"}),)


def qa_source_totals(aggregate, build_link):
    opens = {}
    for _, label, total in aggregate.pages:
        opens[label] = opens.get(label, 0) + total
    clicks = dict(aggregate.links)
    return sum(opens.values()), [
        (label, opens.get(label, 0), clicks.get(label, 0), build_link(key) if key in CHANNELS else None)
        for key, label in SOURCES.items()
    ]


MARKETING_REPORT_SQL = """
    WITH per_event AS (
        SELECT visit, source, event,
            ROW_NUMBER() OVER (PARTITION BY visit ORDER BY created_at, page, event, source) AS position
        FROM pd_site_funnel
        WHERE created_at >= %s
    ), per_visit AS (
        SELECT visit, MAX(CASE WHEN position = 1 THEN source END) AS first_source,
            MAX(CASE WHEN event = 'booking' THEN 1 ELSE 0 END) AS opened_booking,
            MAX(CASE WHEN event = 'telegram' THEN 1 ELSE 0 END) AS opened_telegram
        FROM per_event
        GROUP BY visit
    )
    SELECT first_source, COUNT(*) AS visits, SUM(opened_booking) AS bookings, SUM(opened_telegram) AS telegram
    FROM per_visit GROUP BY first_source
"""


def marketing_totals(rows):
    labels = {alias: name for name, aliases in MARKETING_CHANNELS for alias in aliases}
    counts = {name: [0, 0, 0] for name, _ in MARKETING_CHANNELS}
    counts["Неизвестно"] = [0, 0, 0]
    for source, visits, bookings, telegram in rows:
        result = counts[labels.get(source, "Неизвестно")]
        result[0] += visits
        result[1] += bookings
        result[2] += telegram
    return list(counts.items())


def follower_totals(rows):
    by_channel = {}
    for channel, day, followers in rows:
        by_channel.setdefault(channel, {})[day] = followers
    out = []
    for channel, _ in MARKETING_CHANNELS[:-1]:
        observations = by_channel.get(channel, {})
        if not observations:
            out.append((channel, None, None, None, None))
            continue
        day = max(observations)
        latest = observations[day]
        week = observations.get(day - timedelta(days=7))
        month = observations.get(day - timedelta(days=30))
        out.append((channel, latest, latest - week if week is not None else None,
                    latest - month if month is not None else None, day.isoformat()))
    return out


def normalize(payload):
    if not isinstance(payload, dict):
        return None
    visit, page, event, source, campaign = (
        payload.get(key, "") for key in ("visit", "page", "event", "source", "campaign")
    )
    if (not all(isinstance(value, str) for value in (visit, page, event, source, campaign))
            or not VISIT.fullmatch(visit) or page not in PAGES or event not in EVENTS
            or not LABEL.fullmatch(source) or (campaign and not LABEL.fullmatch(campaign))
            or (event != "view" and page != "/order-map.html")):
        return None
    return visit, page, event, source.lower(), campaign.lower()


def register(app, authorized, connect, *, aggregate_qa=False):
    if aggregate_qa:
        from pd_site_aggregate import register as register_aggregates
        register_aggregates(app, connect)
    schema_lock = Lock()
    initialized = False

    def ensure_schema():
        nonlocal initialized
        with schema_lock:
            if initialized:
                return
            with connect() as conn:
                conn.execute("SELECT pg_advisory_xact_lock(192784221, 25)")
                conn.execute("""CREATE TABLE IF NOT EXISTS pd_site_funnel (
                    visit text NOT NULL, page text NOT NULL, event text NOT NULL,
                    source text NOT NULL, campaign text NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (visit, page, event))""")
                conn.execute("CREATE INDEX IF NOT EXISTS pd_site_funnel_created ON pd_site_funnel(created_at)")
            initialized = True

    @app.route("/site-events", methods=["POST", "OPTIONS"])
    def pd_site_event():
        if request.headers.get("Origin") != ORIGIN:
            abort(403)
        headers = {
            "Access-Control-Allow-Origin": ORIGIN,
            "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Cache-Control": "no-store",
            "Vary": "Origin",
        }
        if request.method == "OPTIONS":
            return Response(status=204, headers=headers)
        if request.content_length is None or not 0 < request.content_length <= 1024:
            return Response(status=413, headers=headers)
        event = normalize(request.get_json(silent=True))
        if event is None:
            return Response(status=400, headers=headers)
        ensure_schema()
        with connect() as conn:
            conn.execute("""INSERT INTO pd_site_funnel(visit,page,event,source,campaign)
                VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""", event)
            conn.execute("DELETE FROM pd_site_funnel WHERE created_at < NOW() - INTERVAL '30 days'")
        return Response(status=204, headers=headers)

    @app.get("/dispatch/analytics")
    def pd_site_analytics():
        if not authorized():
            return redirect(url_for("pd_dispatch_login"))
        ensure_schema()
        with connect() as conn:
            totals = conn.execute("""SELECT COUNT(DISTINCT visit),
                COUNT(*) FILTER (WHERE event='view'),
                COUNT(DISTINCT visit) FILTER (WHERE event='booking'),
                COUNT(DISTINCT visit) FILTER (WHERE event='telegram')
                FROM pd_site_funnel WHERE created_at >= NOW() - INTERVAL '30 days'""").fetchone()
            sources = conn.execute("""SELECT source, campaign, COUNT(DISTINCT visit) AS visits
                FROM pd_site_funnel WHERE created_at >= NOW() - INTERVAL '30 days'
                GROUP BY source, campaign ORDER BY visits DESC, source, campaign LIMIT 50""").fetchall()
            steps = conn.execute("""SELECT created_at AT TIME ZONE 'UTC', visit, page, event
                FROM pd_site_funnel WHERE created_at >= NOW() - INTERVAL '30 days'
                ORDER BY created_at DESC LIMIT 100""").fetchall()
        return Response(render_template_string(REPORT, totals=totals, sources=sources, steps=steps,
                        labels={"view":"Просмотр", "booking":"Форма заказа", "telegram":"Переход в Telegram"}),
                        content_type="text/html; charset=utf-8",
                        headers={"Cache-Control":"private, no-store", "X-Robots-Tag":"noindex",
                                 "Content-Security-Policy":"default-src 'none'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"})


    @app.get("/dispatch/marketing")
    def pd_marketing():
        if not authorized():
            return redirect(url_for("pd_dispatch_login"))
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=30)
        aggregate = None
        try:
            with connect() as conn:
                conn.execute("SET TRANSACTION READ ONLY")
                available = conn.execute("SELECT to_regclass('pd_site_funnel')").fetchone()[0] is not None
                rows = conn.execute(MARKETING_REPORT_SQL, (cutoff,)).fetchall() if available else []
                snapshots = conn.execute("SELECT to_regclass('pd_marketing_follower_snapshots')").fetchone()[0]
                follower_rows = conn.execute("""
                    SELECT channel, observed_on, followers
                    FROM pd_marketing_follower_snapshots
                    WHERE observed_on BETWEEN %s AND %s
                """, (now.date() - timedelta(days=60), now.date())).fetchall() if snapshots else []
        except Exception as exc:
            app.logger.warning("Marketing report unavailable (%s)", type(exc).__name__)
            available, rows, follower_rows = False, [], []
        if aggregate_qa:
            from pd_site_aggregate import Summary, summary
            try:
                with connect() as conn:
                    conn.execute("SET TRANSACTION READ ONLY")
                    aggregate = summary(conn)
            except Exception as exc:
                app.logger.warning("Aggregate report unavailable (%s)", type(exc).__name__)
                aggregate = Summary([], [])
        qa_total, qa_channels = (0, [])
        if aggregate is not None:
            qa_total, qa_channels = qa_source_totals(aggregate, lambda key: url_for("pd_qa_traffic_link", source=key))
        channels = marketing_totals(rows)
        return Response(
            render_template_string(MARKETING_REPORT, available=available, channels=channels,
                                   aggregate=aggregate, qa_total=qa_total, qa_channels=qa_channels,
                                   site_url=ORIGIN, site_visits=sum(totals[0] for _, totals in channels),
                                   followers=follower_totals(follower_rows)),
            content_type="text/html; charset=utf-8",
            headers={
                "Cache-Control": "private, no-store",
                "X-Robots-Tag": "noindex",
                "Content-Security-Policy": "default-src 'none'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
            },
        )
