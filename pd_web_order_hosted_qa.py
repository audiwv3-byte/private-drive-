"""One fixed direct website booking on the existing isolated Transfer QA database."""
from datetime import datetime, timezone
from contract import normalize_route
from psycopg.types.json import Jsonb
import hashlib
import re
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo
from flask import Flask, jsonify, request, Response
import psycopg
from pd_transfer_launch_qa import LaunchDenied, verified_tester
from pd_transfer_pg_qa import BOT_ID, checked, read_config

HOST='private-drive-miniapp-buttons-qa.onrender.com'
ORIGIN='https://'+HOST
PREFIX='/website-qa'
ROUTE_PREFIX='web-order-qa-'
COOKIE='__Host-pd-web-order-qa'
START_RE=re.compile(ROUTE_PREFIX+r'[A-Za-z0-9_-]{32}')
OWNER_Q="""SELECT o.id,o.status FROM public.pd_dispatch_orders o
JOIN public.pd_telegram_order_owners p ON p.order_id=o.id
WHERE o.source='web' AND o.booking_details->>'qa_instance'=%s
AND o.booking_details->>'qa_flow'='website-direct-fixture' AND p.telegram_id=%s"""
WEB="""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>PRIVATE DRIVE · Заказ сайта QA</title><link rel=stylesheet href="/website-qa/style.css"><main><h1>Заказ с сайта · QA</h1><p>Закрытая проверка для владельца. Реальная машина не приедет, деньги не спишутся.</p><p><strong>QA A → QA B</strong><br>Тестовая цена: 4,00 €</p><p id="status" role="status">Для проверки войди через Transfer.</p><button id="login">Войти через Transfer</button><button id="order" hidden>Отправить тестовую заявку</button><a id="transfer" hidden target="_blank" rel="noopener noreferrer">Открыть Transfer для входа</a><p><a id="detailed-route" href="/website-qa/route-form" hidden>Тестовая поездка с остановками</a></p><p><a id="receipt" href="/website-qa/queue" hidden>Открыть тестовую очередь сайта</a></p></main><script src="/website-qa/browser.js" defer></script>"""
CALLBACK="""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Transfer · Вход на сайт QA</title><link rel=stylesheet href="/website-qa/style.css"><main><h1>Вход на тестовый сайт</h1><p id="status" role="status">Подтверждаем аккаунт Transfer…</p></main><script src="https://telegram.org/js/telegram-web-app.js"></script><script src="/website-qa/telegram.js" defer></script>"""
CSS="""body{background:#12100c;color:#ffe9bb;font:17px system-ui;margin:0;padding:24px}main{max-width:560px;margin:12vh auto 0}button,a{color:#161004;background:#ffd466;display:inline-block;border:0;border-radius:10px;font:inherit;font-weight:650;padding:12px;margin:6px 6px 5px 0} [hidden]{display:none!important}a:focus,button:focus{outline:2px solid white;outline-offset:3px}"""
BROWSER="""const q=id=>document.getElementById(id),statusEl=q('status'),login=q('login'),button=q('order'),link=q('transfer');let req,wait;
async function api(path,body) {
 const o=await fetch('/website-qa/'+path,{method:body?'POST':'GET',credentials:'same-origin',cache:'no-store',...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
 return [o.status, await o.json()];
}
async function refresh(){ const [code,x]=await api('session');if(code!==200||!x.authorized)return false;
 clearInterval(wait); login.hidden=true;link.hidden=true;button.hidden=false;q('receipt').hidden=false;q('detailed-route').hidden=false;statusEl.textContent='Вход подтверждён. Можно отправить тестовую заявку.';return true; }
refresh().catch(()=>{});
login.onclick=async()=>{login.disabled=true;try{
 const [code,x]=await api('challenge',{});if(code!==200)throw Error();
 link.href='https://t.me/Privatdraivbot?startapp='+encodeURIComponent(x.challenge);link.hidden=false;statusEl.textContent='Открой Transfer по ссылке. После подтверждения вернись сюда.';
 const until=Date.now()+120000;clearInterval(wait);wait=setInterval(()=>{if(Date.now()>until){clearInterval(wait);statusEl.textContent='Проверка входа истекла. Нажми «Войти через Transfer» ещё раз.';return}refresh().catch(()=>{});},2500);
}catch{statusEl.textContent='Не удалось начать вход. Попробуй ещё раз.';}finally{login.disabled=false}};
button.onclick=async()=>{button.disabled=true;try{
 if(!req){req=sessionStorage.getItem('pdqaWebFixture')||crypto.randomUUID();sessionStorage.setItem('pdqaWebFixture',req);}
 const [code,x]=await api('order',{request_id:req});if(code!==200)throw Error();
 statusEl.textContent='Тестовая заявка № '+x.order_id+' · без оплаты.';
}catch{statusEl.textContent='Заявка не подтверждена. Повтори отправку: дубль не создастся.';}finally{button.disabled=false}};
"""
TELEGRAM="""const tg=window.Telegram?.WebApp, el=document.getElementById('status');tg?.ready();
const data=tg?.initData||new URLSearchParams(location.hash.slice(1)).get('tgWebAppData')||'';
fetch('/website-qa/transfer-confirm',{method:'POST',credentials:'omit',headers:{'Content-Type':'application/json'},body:JSON.stringify({init_data:data})})
.then(r=>el.textContent=r.ok?'Вход подтверждён. Закрой это окно и вернись на тестовый сайт.':'Вход не подтверждён. Открой свежую ссылку с тестового сайта тем же аккаунтом Transfer.')
.catch(()=>el.textContent='Не удалось связаться с тестовым сервером.');
"""
def is_entry(query):
    if len(query)>1024: return False
    try:
        values=parse_qs(query,keep_blank_values=True,max_num_fields=16).get('tgWebAppStartParam',[])
        return len(values)==1 and bool(START_RE.fullmatch(values[0]))
    except ValueError: return False

def utc_now():return datetime.now(timezone.utc)

def create_app():
    app=Flask(__name__)
    app.config['MAX_CONTENT_LENGTH']=9200
    lock=Lock()
    sessions={}
    challenges={}

    @app.before_request
    def guard():
        if request.host!=HOST or (not request.is_secure and request.headers.get('X-Forwarded-Proto')!='https') or not read_config(): return '',404
        if request.method=='POST' and (request.headers.get('Origin')!=ORIGIN or request.mimetype!='application/json'):return '',403

    @app.after_request
    def headers(r):
        r.headers.update({'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer','X-Robots-Tag':'noindex, nofollow','X-Content-Type-Options':'nosniff',
         'Content-Security-Policy':"default-src 'none'; script-src 'self' https://telegram.org; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"})
        return r

    def prune(now):
        for sid,x in list(sessions.items()):
            if x['expires']<=now:
                challenges.pop(x.get('challenge'),None)
                sessions.pop(sid,None)

    def authorized():
        with lock:
            prune(monotonic())
            x=sessions.get(request.cookies.get(COOKIE,''))
            return x.get('uid') if x else None

    @app.get('/')
    @app.get('/order-map.html')
    def form():return Response(WEB,mimetype='text/html')
    @app.get('/telegram')
    def telegram():return Response(CALLBACK,mimetype='text/html')
    @app.get('/style.css')
    def css():return Response(CSS,mimetype='text/css')
    @app.get('/browser.js')
    def browser():return Response(BROWSER,mimetype='application/javascript')
    @app.get('/telegram.js')
    def telegram_script():return Response(TELEGRAM,mimetype='application/javascript')
    @app.get('/session')
    def state():return jsonify(authorized=authorized() is not None)

    @app.post('/challenge')
    def make_challenge():
        if request.get_json(silent=True)!={}:return '',400
        token=ROUTE_PREFIX+secrets.token_urlsafe(24)
        sid=secrets.token_urlsafe(32)
        with lock:
            now=monotonic();prune(now)
            old=sessions.get(request.cookies.get(COOKIE,''))
            if old and old.get('uid'):return '',409
            if old:challenges.pop(old.get('challenge'),None)
            if len(sessions)>=128:return '',429
            sessions[sid]={'expires':now+120,'challenge':token}
            challenges[token]=sid
        r=jsonify(challenge=token)
        r.set_cookie(COOKIE,sid,secure=True,httponly=True,samesite='Strict',path='/',max_age=1800)
        return r

    @app.post('/transfer-confirm')
    def confirm():
        d=request.get_json(silent=True)
        if not isinstance(d,dict) or set(d)!={'init_data'}:return '',400
        _,_,tester=read_config()
        try:
            raw=d['init_data']
            uid=verified_tester(raw,BOT_ID,tester)
            challenge=parse_qs(raw,strict_parsing=True,max_num_fields=25)['start_param'][0]
            if not START_RE.fullmatch(challenge):return '',403
        except (LaunchDenied,ValueError,KeyError):return '',403
        with lock:
            now=monotonic();prune(now)
            sid=challenges.pop(challenge,None)
            x=sessions.get(sid) if sid else None
            if x is None or x.get('challenge')!=challenge:return '',403
            x.pop('challenge',None);x.update(expires=now+1800,uid=uid)
        return jsonify(authorized=True)

    def read_rows(uid):
        dsn,marker,tester=read_config()
        if uid!=tester:return None
        try:
            with psycopg.connect(dsn,connect_timeout=4,options='-c statement_timeout=4000') as db:
                if not checked(db,marker):return None
                return db.execute(OWNER_Q+' ORDER BY o.created_at DESC LIMIT 10',(str(marker),uid)).fetchall()
        except psycopg.Error:return None

    @app.get('/queue')
    def queue():
        uid=authorized()
        if uid is None:return '',401
        rows=read_rows(uid)
        if rows is None:return '',503
        # The DB enforces UUID and a fixed enum; still avoid embedding arbitrary text.
        items=''.join('<li>'+str(UUID(str(oid)))+' · '+('Заявка получена' if state=='requested' else 'Статус изменился')+'</li>' for oid,state in rows)
        return Response('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Очередь QA</title><link rel=stylesheet href="/website-qa/style.css"><h1>Тестовая очередь сайта</h1><p>Только заявки закрытого теста, без оплаты.</p><ul>'+items+'</ul>',mimetype='text/html')

    @app.post('/order')
    def order():
        uid=authorized()
        if uid is None:return jsonify(error='sign_in_required'),401
        d=request.get_json(silent=True)
        dsn,marker,tester=read_config()
        if uid!=tester:return '',403
        try:
            if not isinstance(d,dict) or set(d)!={'request_id'} or len(d['request_id'])!=36:raise ValueError()
            rid=UUID(d['request_id'])
            if rid.version!=4:raise ValueError()
        except (ValueError,TypeError,AttributeError):return '',400
        nonce=hashlib.sha256(f'web-qa:{marker}:{uid}:{rid}'.encode()).hexdigest()
        try:
            with psycopg.connect(dsn,connect_timeout=4,options='-c statement_timeout=4000') as db:
                if not checked(db,marker):return '',503
                db.execute("SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtext(%s)::bigint)",('web-order-fixtures:'+str(marker),))
                previous=db.execute(OWNER_Q+' AND o.source_order_id=%s',(str(marker),uid,nonce)).fetchone()
                if previous:return jsonify(order_id=str(previous[0]),total_cents=400,paid=False)
                if len(db.execute(OWNER_Q+' LIMIT 10',(str(marker),uid)).fetchall())>=10:return '',409
                oid=uuid4()
                when=datetime.now(ZoneInfo('Europe/Vilnius'))
                row=db.execute("""INSERT INTO public.pd_dispatch_orders
                  (id,source,source_order_id,fingerprint,origin,destination,trip_date,trip_time,booking_details)
                  VALUES (%s,'web',%s,%s,'QA A','QA B',%s,%s,jsonb_build_object('qa_instance',%s::text,
                   'qa_flow','website-direct-fixture','fare_preview_eur',4.00,'payment_mode','disabled'))
                  RETURNING id""",(oid,nonce,nonce,when.strftime('%Y-%m-%d'),when.strftime('%H:%M'),str(marker))).fetchone()
                db.execute('INSERT INTO public.pd_telegram_order_owners (order_id,telegram_id) VALUES (%s,%s)',(row[0],uid))
            return jsonify(order_id=str(oid),total_cents=400,paid=False)
        except psycopg.Error:return jsonify(error='qa_database_unavailable'),503
    @app.get('/route-form')
    def route_form():
        if authorized() is None:return '',401
        return Response("""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>PRIVATE DRIVE · Маршрут QA</title><link rel=stylesheet href="/website-qa/style.css">
<h1>Тестовая поездка туда и обратно</h1><p>QA A → QA B. Только тестовые остановки и время Вильнюса. Без оплаты.</p>
<form id="routeForm">
<label for="pickup">Отправление по Вильнюсу</label><input id="pickup" type="datetime-local" required>
<label for="return">Возврат по Вильнюсу</label><input id="return" type="datetime-local">
<fieldset><legend>Остановки по дороге туда</legend>
<label for="stop1">Первая</label><select required id="stop1"><option value="">Выбери остановку</option><option>QA-S1</option><option>QA-S2</option><option>QA-S3</option></select>
<label for="stop2">Вторая</label><select id="stop2"><option value="">Без остановки</option><option>QA-S1</option><option>QA-S2</option><option>QA-S3</option></select>
<label for="stop3">Третья</label><select id="stop3"><option value="">Без остановки</option><option>QA-S1</option><option>QA-S2</option><option>QA-S3</option></select>
</fieldset><button type="submit">Отправить тестовую заявку</button></form>
<p id="receipt" role="status"></p><script defer src="/website-qa/route-form.js"></script>""",mimetype='text/html')

    @app.get('/route-form.js')
    def route_form_js():
        if authorized() is None:return '',401
        return Response("""const el=id=>document.getElementById(id);
let previousPayload, requestId;
el('routeForm').addEventListener('submit',async e=>{
 e.preventDefault();
 const form=e.currentTarget, btn=form.querySelector('button'), receipt=el('receipt');
 const route={pickup_zone:'Europe/Vilnius',pickup_local:el('pickup').value,return_local:el('return').value||null,direction:'round-trip',stop_ids:['stop1','stop2','stop3'].map(id=>el(id).value).filter(Boolean)};
 const payload=JSON.stringify(route);
 if(payload!==previousPayload){previousPayload=payload;requestId=crypto.randomUUID();}
 btn.disabled=true;
 try{
  const res=await fetch('/website-qa/route-order',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request_id:requestId,route})});
  if(!res.ok)throw Error();
  const x=await res.json();
  receipt.textContent='Тестовая заявка № '+x.order_id+' · цена ожидает подтверждения · без оплаты';
 }catch{receipt.textContent='Заявка не подтверждена. Проверь время и остановки.';}
 finally{btn.disabled=false;}
});
""",mimetype='application/javascript')

    @app.post('/route-order')
    def route_order():
        uid=authorized()
        if uid is None:return jsonify(error='sign_in_required'),401
        dsn,marker,tester=read_config()
        if uid!=tester:return '',403
        body=request.get_json(silent=True)
        try:
            if not isinstance(body,dict) or set(body)!={'request_id','route'}:raise ValueError('bad_fields')
            if not isinstance(body['request_id'],str) or len(body['request_id'])!=36:raise ValueError('bad_request_id')
            rid=UUID(body['request_id'])
            if rid.version!=4:raise ValueError('bad_request_id')
            route=body['route']
            if not isinstance(route,dict) or set(route)!={'pickup_zone','pickup_local','return_local','direction','stop_ids'}:
                raise ValueError('bad_fields')
            if route['direction']!='round-trip' or not isinstance(route['stop_ids'],list) or not all(isinstance(s,str) and s in ('QA-S1','QA-S2','QA-S3') for s in route['stop_ids']):
                raise ValueError('fixture_only')
            if not route['stop_ids'] or len(set(route['stop_ids']))!=len(route['stop_ids']):raise ValueError('bad_stops')
            # Normalize shape independently of the clock. Exact retries still return the same order after pickup.
            normalized=normalize_route(route,now=datetime(2000,1,1,tzinfo=timezone.utc))
        except (ValueError,TypeError,AttributeError) as err:return jsonify(error=str(err)),400
        nonce=hashlib.sha256(f'web-qa-detailed:{marker}:{uid}:{rid}'.encode()).hexdigest()
        details=dict(normalized,qa_instance=str(marker),qa_flow='website-detailed-fixture',payment_mode='disabled')
        record_query="""SELECT o.id,o.booking_details FROM public.pd_dispatch_orders o
            JOIN public.pd_telegram_order_owners t ON t.order_id=o.id
            WHERE o.source='web' AND o.booking_details->>'qa_instance'=%s
            AND o.booking_details->>'qa_flow'='website-detailed-fixture' AND t.telegram_id=%s"""
        def response(oid):return jsonify(order_id=str(oid),total_cents=None,price_state='pending_confirmation',paid=False)
        try:
            with psycopg.connect(dsn,connect_timeout=4,options='-c statement_timeout=4000') as db:
                if not checked(db,marker):return '',503
                db.execute("SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtext(%s)::bigint)",('web-detailed-fixtures:'+str(marker),))
                previous=db.execute(record_query+' AND o.source_order_id=%s',(str(marker),uid,nonce)).fetchone()
                if previous:
                    if previous[1]!=details:return jsonify(error='request_id_conflict'),409
                    return response(previous[0])
                try:normalize_route(route,now=utc_now())
                except ValueError as err:return jsonify(error=str(err)),400
                if len(db.execute(record_query+' LIMIT 10',(str(marker),uid)).fetchall())>=10:return '',409
                day,when=route['pickup_local'].split('T')
                oid=uuid4()
                db.execute("""INSERT INTO public.pd_dispatch_orders
                  (id,source,source_order_id,fingerprint,origin,destination,trip_date,trip_time,booking_details)
                  VALUES (%s,'web',%s,%s,'QA A','QA B',%s,%s,%s)""",(oid,nonce,nonce,day,when,Jsonb(details)))
                db.execute('INSERT INTO public.pd_telegram_order_owners (order_id,telegram_id) VALUES (%s,%s)',(oid,uid))
            return response(oid)
        except psycopg.Error:return jsonify(error='qa_database_unavailable'),503

    return app

application=create_app()
