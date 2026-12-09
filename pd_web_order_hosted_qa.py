"""One fixed direct website booking on the existing isolated Transfer QA database."""
from datetime import datetime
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
WEB="""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>PRIVATE DRIVE · Заказ сайта QA</title><link rel=stylesheet href="/website-qa/style.css"><main><h1>Заказ с сайта · QA</h1><p>Закрытая проверка для владельца. Реальная машина не приедет, деньги не спишутся.</p><p><strong>QA A → QA B</strong><br>Тестовая цена: 4,00 €</p><p id="status" role="status">Для проверки войди через Transfer.</p><button id="login">Войти через Transfer</button><button id="order" hidden>Отправить тестовую заявку</button><a id="transfer" hidden target="_blank" rel="noopener noreferrer">Открыть Transfer для входа</a><p><a id="receipt" href="/website-qa/queue" hidden>Открыть тестовую очередь сайта</a></p></main><script src="/website-qa/browser.js" defer></script>"""
CALLBACK="""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Transfer · Вход на сайт QA</title><link rel=stylesheet href="/website-qa/style.css"><main><h1>Вход на тестовый сайт</h1><p id="status" role="status">Подтверждаем аккаунт Transfer…</p></main><script src="https://telegram.org/js/telegram-web-app.js"></script><script src="/website-qa/telegram.js" defer></script>"""
CSS="""body{background:#12100c;color:#ffe9bb;font:17px system-ui;margin:0;padding:24px}main{max-width:560px;margin:12vh auto 0}button,a{color:#161004;background:#ffd466;display:inline-block;border:0;border-radius:10px;font:inherit;font-weight:650;padding:12px;margin:6px 6px 5px 0} [hidden]{display:none!important}a:focus,button:focus{outline:2px solid white;outline-offset:3px}"""
BROWSER="""const q=id=>document.getElementById(id),statusEl=q('status'),login=q('login'),button=q('order'),link=q('transfer');let req,wait;
async function api(path,body) {
 const o=await fetch('/website-qa/'+path,{method:body?'POST':'GET',credentials:'same-origin',cache:'no-store',...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
 return [o.status, await o.json()];
}
async function refresh(){ const [code,x]=await api('session');if(code!==200||!x.authorized)return false;
 clearInterval(wait); login.hidden=true;link.hidden=true;button.hidden=false;q('receipt').hidden=false;statusEl.textContent='Вход подтверждён. Можно отправить тестовую заявку.';return true; }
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
    return app

application=create_app()
