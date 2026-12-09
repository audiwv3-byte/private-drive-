"""Authenticated, read-only view of the separate Transfer QA queue."""
import os
import re
import uuid

from zoneinfo import ZoneInfo
from contextlib import contextmanager
from flask import abort, make_response, render_template_string
from psycopg import Error, connect
from psycopg.conninfo import conninfo_to_dict

ROLE="transfer_qa_dispatch_reader"
DB="private_drive_test"
HTML="""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Transfer · тестовая диспетчерская</title>
<h1>Transfer · тестовая диспетчерская</h1>
<p>Только тестовые заявки. Без назначения водителя и оплаты.</p>
{% if rows %}<table><caption>Тестовые заявки Transfer</caption><thead><tr><th>Номер</th><th>Маршрут</th><th>Статус</th><th>Время Вильнюса</th></tr></thead><tbody>
{% for oid,origin,dest,status,when in rows %}<tr><td>{{ oid }}</td><td>{{ origin }} → {{ dest }}</td><td>{{ status }}</td><td>{{ when }}</td></tr>{% endfor %}
</tbody></table>{% else %}<p>Тестовых заявок пока нет.</p>{% endif %}
<p><a href="/dispatch">Вернуться в тестовую диспетчерскую</a></p></html>"""
STATUS={"requested":"Новая","assigned":"Назначена","approaching":"Машина едет",
        "underway":"В пути","finished":"Завершена","cancelled":"Отменена"}

def settings():
    if os.getenv("PD_DISPATCH_STAGING_ONLY")!="1" or os.getenv("PD_DISPATCH_TRANSFER_QA")!="1":
        return None
    dsn=os.getenv("PD_DISPATCH_TRANSFER_QA_DSN","")
    host=os.getenv("PD_DISPATCH_TRANSFER_QA_HOST","")
    try:
        marker=uuid.UUID(os.getenv("PD_DISPATCH_TRANSFER_QA_INSTANCE",""))
        v=conninfo_to_dict(dsn)
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,251}",host): return None
        if (v.keys()-{"host","port","dbname","user","password","sslmode","sslrootcert"} or
            v.get("host")!=host or v.get("dbname")!=DB or v.get("user")!=ROLE or
            v.get("sslmode")!="verify-full" or not v.get("sslrootcert") or not v.get("password") or
            not re.fullmatch(r"[0-9]{1,5}",v.get("port",""))): return None
        return dsn,marker
    except (ValueError,Error):
        return None

@contextmanager
def connection(dsn):
    with connect(dsn,connect_timeout=4,options="-c statement_timeout=4000") as db:
        db.execute("SET TRANSACTION READ ONLY")
        yield db

def register(app, authorized):
    if app.name!="private_drive_dispatcher_staging":return
    @app.get("/dispatch/transfer-qa")
    def transfer_qa_orders():
        if not authorized():abort(401)
        cfg=settings()
        if not cfg:abort(404)
        dsn,marker=cfg
        try:
            with connection(dsn) as db:
                if db.execute("SELECT current_database(),current_user").fetchone()!=(DB,ROLE):abort(503)
                guard=db.execute("SELECT instance_id FROM public.pd_transfer_qa_dispatch_marker").fetchone()
                if guard!=(marker,):abort(503)
                data=db.execute("""SELECT order_id,origin,destination,status,created_at
                    FROM public.pd_transfer_qa_dispatch_orders ORDER BY created_at DESC LIMIT 25""").fetchall()
            tz=ZoneInfo("Europe/Vilnius")
            rows=[(str(oid),origin,dest,STATUS.get(status,"Неизвестен"),when.astimezone(tz).strftime("%d.%m.%Y %H:%M"))
                  for oid,origin,dest,status,when in data]
        except Error:
            abort(503)
        result=make_response(render_template_string(HTML,rows=rows))
        result.headers.update({"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow",
            "Content-Security-Policy":"default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"})
        return result
