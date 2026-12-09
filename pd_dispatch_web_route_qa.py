from datetime import datetime
from zoneinfo import ZoneInfo
from flask import abort, make_response, render_template_string
from psycopg import Error
from pd_dispatch_transfer_qa import settings,connection,DB,ROLE

def register(app,authorized):
    if app.name!='private_drive_dispatcher_staging':return
    @app.get('/dispatch/web-route-qa')
    def web_route_qa():
        if not authorized():abort(401)
        cfg=settings()
        if not cfg:abort(404)
        dsn,marker=cfg
        try:
            with connection(dsn) as db:
                if db.execute('SELECT current_database(),current_user').fetchone()!=(DB,ROLE):abort(503)
                if db.execute('SELECT instance_id FROM public.pd_transfer_qa_dispatch_marker').fetchone()!=(marker,):abort(503)
                rows=db.execute("""SELECT order_id,origin,destination,status,pickup_zone,
                    pickup_at,return_at,outbound_stop_ids,return_route,price_state
                    FROM public.pd_web_qa_routes ORDER BY pickup_at DESC,order_id LIMIT 25""").fetchall()
            def pretty(utc,tz):
                return datetime.fromisoformat(utc).astimezone(ZoneInfo(tz)).strftime('%d.%m.%Y %H:%M') if utc else 'согласовать'
            values=[(oid,a,b,status,pretty(pickup,tz),pretty(back,tz),stops,rr,price)
                  for oid,a,b,status,tz,pickup,back,stops,rr,price in rows]
        except (Error,ValueError,TypeError):abort(503)
        result=make_response(render_template_string('''<!doctype html><html lang="ru"><meta charset="utf-8">
<title>Тестовая диспетчерская · Заявки сайта</title><h1>Тестовые заявки сайта</h1>
<p>Время Вильнюса. Оплата отключена.</p>
{% for oid,a,b,status,pickup,back,stops,rr,price in rows %}
<article><h2>{{oid}}</h2><p>{{a}} → {{b}}</p><p>Отправление: {{pickup}}</p>
<ol>{% for stop in stops %}<li>{{stop}}</li>{% endfor %}</ol>
<p>Возврат: {{back}} · {{'напрямую' if rr=='direct' else rr}}</p>
<p>Цена: {{'ожидает подтверждения' if price=='pending_confirmation' else price}}</p>
<p>Статус: {{'Новая' if status=='requested' else 'Обновлена'}}</p></article>{% endfor %}</html>''',rows=values))
        result.headers.update({'Cache-Control':'private, no-store','X-Robots-Tag':'noindex, nofollow',
            'Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'; form-action 'none'"})
        return result
