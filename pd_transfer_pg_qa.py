"""Standalone Transfer QA only. No live integrations are imported."""
from datetime import datetime
import hashlib
import os
import re
import uuid
from zoneinfo import ZoneInfo

from flask import Flask, jsonify, request, Response
import psycopg
from psycopg.conninfo import conninfo_to_dict
from pd_transfer_launch_qa import verified_tester, LaunchDenied

BOT_ID = 9147496156  # Transfer; not configurable
DB_USER = 'transfer_qa_runtime'
DB_NAME = 'private_drive_test'
PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Transfer · PostgreSQL QA</title><link rel="stylesheet" href="/transfer-pg-qa/qa.css"><script src="https://telegram.org/js/telegram-web-app.js"></script>
<h1>Transfer · тестовый заказ</h1><p>QA A → QA B · 4,00 €. Без машины, уведомлений и оплаты.</p>
<p id="status" role="status">Проверяем вход…</p><button id="submit" hidden>Создать тестовый заказ</button>
<script src="/transfer-pg-qa/qa.js" defer></script>"""
CSS = """html {
  color-scheme: light;
  --bg: #ffffff; --fg: #18181b;
}
@media (prefers-color-scheme: dark) {
  html:not([data-theme="light"]) {
    color-scheme: dark;
    --bg: #18181b; --fg: #f4f4f5;
  }
}
html[data-theme="dark"] {
  color-scheme: dark;
  --bg: #18181b; --fg: #f4f4f5;
}
html, body { background: var(--bg); color: var(--fg); }
body { margin: 0 auto; max-width: 38rem; padding: 1.125rem; font: 1rem/1.5 system-ui, sans-serif; }
h1 { font-size: 1.375rem; }
#status { overflow-wrap: anywhere; min-height: 1.5em; }
#submit { min-height: 44px; padding: .5em 1em; border: 2px solid #161209; border-radius: .75rem;
  font: inherit; font-weight: 750; color: #161209; background: #ffd546; opacity: 1;
  -webkit-text-fill-color: #161209; }
#submit:disabled { background: #efcf68; cursor: default; }
#submit:focus-visible { outline: 3px solid var(--fg); outline-offset: 3px; }
"""
JS = """const tg=window.Telegram?.WebApp, statusEl=document.querySelector('#status'),
button=document.querySelector('#submit');
function applyTheme() {
 const theme=tg?.colorScheme;
 if(theme==='light'||theme==='dark') document.documentElement.dataset.theme=theme;
 else delete document.documentElement.dataset.theme;
}
applyTheme();
tg?.onEvent?.('themeChanged',applyTheme);
tg?.ready();
const sdkData=tg?.initData||'';
// Only the original signed data is passed on; the server always verifies it.
const launchData=sdkData||new URLSearchParams(location.hash.slice(1)).get('tgWebAppData')||'';
const headers={'Content-Type':'application/json','X-Telegram-Init-Data':launchData};
const authMessages={
 init_missing:'Telegram не передал данные входа (T1).',
 signature_missing:'Telegram передал данные без подписи (T2).',
 signature_invalid:'Не удалось подтвердить подпись запуска Transfer (T3).',
 auth_expired:'Сеанс Telegram устарел (T4). Закрой и открой тест снова.',
 tester_mismatch:'Этот аккаунт Telegram не добавлен к тесту Transfer (T5).',
 malformed:'Данные запуска Telegram не удалось прочитать (T6).'
};
const launchKey=crypto.randomUUID();
async function call(method) {
 const result=await fetch('/transfer-pg-qa/qa/order',{method,headers,cache:'no-store',
 ...(method==='POST'?{body:JSON.stringify({request_id:launchKey})}:{})});
 if(!result.ok){const error=await result.json().catch(()=>({})); throw Error(result.status===401?(authMessages[error.reason]||'Вход Transfer не подтверждён.'):'Тестовая база недоступна.');}
 return result.json();
}
call('GET').then(({orders})=>{
 statusEl.textContent=orders.length?'Последний тестовый заказ: '+orders[0].order_id:'Тестовая очередь готова.';
 button.hidden=false;
}).catch(e=>statusEl.textContent=e.message);
button.onclick=async()=>{button.disabled=true;try{
 const order=await call('POST');
 statusEl.textContent='Тестовый заказ № '+order.order_id+' · без оплаты.';
}catch(e){statusEl.textContent=e.message;button.disabled=false;}};
"""

def read_config():
    if (os.getenv('PD_TRANSFER_PG_QA') != '1' or os.getenv('PD_PAYMENT_MODE') != 'disabled'
            or os.getenv('PD_NATIVE_SMS_LIVE') != 'NO'):
        return None
    dsn = os.getenv('PD_TRANSFER_PG_DSN','')
    target = os.getenv('PD_TRANSFER_PG_HOST','')
    tester = os.getenv('PD_TRANSFER_TESTER_ID','')
    try:
        marker = uuid.UUID(os.getenv('PD_TRANSFER_PG_INSTANCE',''))
        cf = conninfo_to_dict(dsn)
        if not re.fullmatch(r'[1-9][0-9]{0,15}',tester): return None
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,251}',target): return None
        if (cf.keys()-{'host','port','dbname','user','password','sslmode','sslrootcert'}
                or cf.get('host')!=target or cf.get('dbname')!=DB_NAME
                or cf.get('user')!=DB_USER or cf.get('sslmode')!='verify-full'
                or not cf.get('sslrootcert') or not cf.get('password')
                or not re.fullmatch(r'[0-9]{1,5}',cf.get('port',''))):
            return None
        return dsn, marker, int(tester)
    except (ValueError,psycopg.Error):
        return None

def checked(db, marker):
    row=db.execute("""SELECT current_database(), current_user, NOT r.rolsuper
                      FROM pg_catalog.pg_roles r WHERE r.rolname=current_user""").fetchone()
    if row != (DB_NAME,DB_USER,True): return False
    if db.execute('SELECT instance_id FROM public.pd_transfer_qa_instance WHERE singleton').fetchone() != (marker,):
        return False
    # Match the schema used by the real dispatcher and order history. Require
    # runtime SELECT/INSERT but not table ownership, UPDATE, DELETE, or TRUNCATE.
    for relation in ('public.pd_dispatch_orders','public.pd_telegram_order_owners'):
        if not db.execute("""SELECT
         has_table_privilege(current_user,%s,'SELECT') AND has_table_privilege(current_user,%s,'INSERT')
         AND NOT has_table_privilege(current_user,%s,'UPDATE,DELETE,TRUNCATE')""",
                         (relation,relation,relation)).fetchone()[0]:
            return False
    return True

def create_app():
    app=Flask(__name__)
    app.config['MAX_CONTENT_LENGTH']=8192
    @app.after_request
    def headers(resp):
        resp.headers.update({'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer',
           'X-Robots-Tag':'noindex, nofollow','X-Content-Type-Options':'nosniff',
           'Content-Security-Policy':"default-src 'self';script-src 'self' https://telegram.org; form-action 'none';base-uri 'none';frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"})
        return resp

    @app.get('/')
    def index():
        return Response(PAGE,mimetype='text/html') if read_config() else ('Not found',404)

    @app.get('/qa.css')
    def stylesheet():
        return Response(CSS,mimetype='text/css') if read_config() else ('Not found',404)

    @app.get('/qa.js')
    def script():
        return Response(JS,mimetype='application/javascript') if read_config() else ('Not found',404)

    @app.route('/qa/order', methods=['GET','POST'])
    def order():
        config=read_config()
        if not config: return jsonify(error='qa_disabled'),503
        dsn, marker, tester=config
        try:
            uid=verified_tester(request.headers.get('X-Telegram-Init-Data'), BOT_ID, tester)
        except LaunchDenied as exc:
            app.logger.warning("Transfer QA launch refused: %s", exc.reason)
            return jsonify(error='telegram_launch_required',reason=exc.reason),401

        nonce=None
        if request.method=='POST':
            data=request.get_json(silent=True)
            if (not isinstance(data,dict) or set(data)!={'request_id'} or
                not isinstance(data['request_id'],str) or
                not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}',data['request_id'])):
                return jsonify(error='invalid_request'),400
            nonce=hashlib.sha256(f'transfer-pg-qa:{marker}:{uid}:{data["request_id"]}'.encode()).hexdigest()
        try:
            with psycopg.connect(dsn,connect_timeout=4,options='-c statement_timeout=4000') as db:
                if not checked(db,marker): return jsonify(error='qa_database_not_verified'),503
                if nonce is None:
                    rows=db.execute("""SELECT o.id,o.status FROM public.pd_dispatch_orders o
                        JOIN public.pd_telegram_order_owners a ON a.order_id=o.id
                        WHERE a.telegram_id=%s AND o.source='telegram_miniapp'
                        AND o.booking_details->>'qa_instance'=%s ORDER BY o.created_at DESC LIMIT 25""",(uid,str(marker))).fetchall()
                    return jsonify(orders=[dict(order_id=str(i),status=s,paid=False) for i,s in rows])
                # One capped fixture per installation. Serialize the count
                # with creation so concurrent retries cannot exceed the limit.
                db.execute("SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtext(%s)::bigint)",
                           ('transfer-pg-qa:'+str(marker),))
                find="""SELECT o.id,o.status FROM public.pd_dispatch_orders o
                    JOIN public.pd_telegram_order_owners a ON a.order_id=o.id
                    WHERE a.telegram_id=%s AND o.source='telegram_miniapp' AND o.source_order_id=%s
                    AND o.booking_details->>'qa_instance'=%s"""
                existing=db.execute(find,(uid,nonce,str(marker))).fetchone()
                if existing: return jsonify(order_id=str(existing[0]),status=existing[1],total_cents=400,paid=False)
                count=db.execute("""SELECT count(*) FROM public.pd_dispatch_orders
                    WHERE source='telegram_miniapp' AND booking_details->>'qa_instance'=%s""",(str(marker),)).fetchone()[0]
                if count>=25: return jsonify(error='qa_order_limit_reached'),409
                oid=uuid.uuid4()
                when=datetime.now(ZoneInfo('Europe/Vilnius'))
                row=db.execute("""INSERT INTO public.pd_dispatch_orders
                  (id,source,source_order_id,fingerprint,origin,destination,trip_date,trip_time,booking_details)
                  VALUES (%s,'telegram_miniapp',%s,%s,'QA A','QA B',%s,%s,
                   jsonb_build_object('qa_instance',%s::text,'fare_preview_eur',4.00,'payment_mode','disabled'))
                  ON CONFLICT (source,source_order_id) DO NOTHING RETURNING id,status""",
                  (oid,nonce,nonce,when.strftime('%Y-%m-%d'),when.strftime('%H:%M'),str(marker))).fetchone()
                if row:
                    db.execute('INSERT INTO public.pd_telegram_order_owners(order_id,telegram_id) VALUES (%s,%s)',(oid,uid))
                else:
                    row=db.execute(find,(uid,nonce,str(marker))).fetchone()
                    if not row: return jsonify(error='request_conflict'),409
                return jsonify(order_id=str(row[0]),status=row[1],total_cents=400,paid=False)
        except psycopg.Error:
            return jsonify(error='qa_database_unavailable'),503

    return app

application=create_app()
