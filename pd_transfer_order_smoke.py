"""Private, synthetic-only Telegram runtime smoke for the Transfer test bot."""
import base64, hashlib, hmac, json, os, re, secrets, sqlite3, subprocess, tempfile, time
from pathlib import Path
from urllib.parse import parse_qsl
from flask import abort, jsonify, request, Response, redirect

BOT_ID=9147496156  # @Privatdraivbot, verified in Telegram Web
KEY_BYTES=bytes.fromhex('302a300506032b6570032100e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d')
COOKIE='pd_transfer_smoke'
PAGE="""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>PRIVATE DRIVE · Transfer QA</title><script src="https://telegram.org/js/telegram-web-app.js"></script>
<h1>Transfer · тестовый заказ</h1><p>Только тест. Без машины и оплаты.</p>
<p>Маршрут: QA A → QA B</p><p id=result role=status>Проверяем вход…</p>
<button type=button id=send hidden>Подтвердить 4,00 €</button>
<script>
const app=window.Telegram?.WebApp, result=document.querySelector('#result'), send=document.querySelector('#send');
async function call(path, body){const r=await fetch('/transfer-order-qa/'+path,{
 method:'POST',headers:{'Content-Type':'application/json','X-Telegram-Init-Data':app?.initData||''},body:JSON.stringify(body)});
 const x=await r.json(); if(!r.ok)throw Error(x.error||'Проверка не прошла'); return x;}
app?.ready();
call('quote',{}).then(q=>{
 result.textContent='Предварительная стоимость: 4,00 €';send.hidden=false;
 send.onclick=async()=>{send.disabled=true;try{
 const order=await call('confirm',{quote:q.quote,total_cents:400});
 result.textContent='Тестовый заказ №'+order.order_id+' сохранён: 4,00 €. Не оплачено.';
 }catch(e){result.textContent=e.message;}finally{send.disabled=false;}};
}).catch(e=>{result.textContent=e.message;});
</script>"""

def verify(raw,verify_signature=None,now=time.time):
    if not isinstance(raw,str) or not 1<=len(raw)<=8192:raise ValueError
    pairs=parse_qsl(raw,strict_parsing=True,keep_blank_values=True,max_num_fields=25,errors='strict')
    fields=dict(pairs)
    if len(fields)!=len(pairs) or any(not re.fullmatch(r'[a-z_]{1,48}',k) or '\n' in v or '\r' in v for k,v in pairs):raise ValueError
    sig=fields.pop('signature')
    fields.pop('hash',None)
    if not re.fullmatch(r'[A-Za-z0-9_-]{86}(?:==)?',sig):raise ValueError
    signature=base64.b64decode(sig.rstrip('=')+'==',altchars=b'-_',validate=True)
    msg=(str(BOT_ID)+':WebAppData\n'+'\n'.join(f'{k}={v}' for k,v in sorted(fields.items()))).encode()
    if not (verify_signature or openssl_verify)(msg,signature):raise ValueError
    if not re.fullmatch(r'\d{1,12}',fields['auth_date']) or not -30<=now()-int(fields['auth_date'])<=900:raise ValueError
    uid=json.loads(fields['user'])['id']
    if type(uid) is not int or uid<1:raise ValueError
    return uid

def openssl_verify(msg,sig):
    with tempfile.TemporaryDirectory(prefix='pd-transfer-auth-') as d:
        base=Path(d)
        for name,content in [('pub',KEY_BYTES),('data',msg),('sig',sig)]:
            (base/name).write_bytes(content)
        r=subprocess.run(['openssl','pkeyutl','-verify','-pubin','-keyform','DER','-inkey',str(base/'pub'),'-rawin','-in',str(base/'data'),'-sigfile',str(base/'sig')],
                         stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2)
        return r.returncode==0

def key():
    val=os.getenv('PD_TRANSFER_SMOKE_KEY','')
    return val if os.getenv('PD_TRANSFER_SMOKE')=='1' and re.fullmatch(r'[A-Za-z0-9_-]{32,64}',val) else ''
def cookie(secret):
    return hmac.new(secret.encode(),b'transfer-orders-cookie',hashlib.sha256).hexdigest()
def launch_redirect():
    secret=key()
    if not secret or not hmac.compare_digest(request.args.get('tgWebAppStartParam',''),secret):
        return None
    response=redirect('/transfer-order-qa',code=302)
    response.set_cookie(COOKIE,cookie(secret),httponly=True,secure=True,samesite="None",max_age=1800)
    return response

def mount(app, verify_launch=verify):
    # This directory and all writes are separate from the rest of the visual QA service.
    directory=tempfile.TemporaryDirectory(prefix='pd-transfer-orders-only-')
    app.extensions['pd_transfer_smoke_tmp']=directory
    db=Path(directory.name)/'synthetic.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE orders (id INTEGER PRIMARY KEY, actor TEXT, quote TEXT UNIQUE, cents INTEGER, paid INTEGER DEFAULT 0)')
    def auth(secret):
        if not hmac.compare_digest(request.cookies.get(COOKIE,''),cookie(secret)):
            abort(404)
        try: return verify_launch(request.headers.get('X-Telegram-Init-Data',''))
        except (ValueError,TypeError,KeyError,OSError,subprocess.TimeoutExpired):return None
    @app.get('/transfer-order-qa')
    def transfer_smoke_page():
        secret=key()
        if not secret:abort(404)
        launch=request.args.get('tgWebAppStartParam','')
        if not hmac.compare_digest(launch,secret) and not hmac.compare_digest(request.cookies.get(COOKIE,''),cookie(secret)):
            abort(404)
        resp=Response(PAGE,mimetype='text/html')
        resp.set_cookie(COOKIE,cookie(secret),httponly=True,secure=True,samesite='None',max_age=1800)
        return resp
    @app.post('/transfer-order-qa/<stage>')
    def transfer_smoke_order(stage):
        secret=key()
        if not secret:abort(404)
        uid=auth(secret)
        if uid is None:return jsonify(error='Открой тест из бота Transfer.'),401
        if not 0 < (request.content_length or 0) <= 1024:return jsonify(error='Некорректный тестовый запрос.'),400
        actor=hmac.new(secret.encode(),('tester:'+str(uid)).encode(),hashlib.sha256).hexdigest()
        if stage=='quote':
            stamp=str(int(time.time()))
            payload=stamp+'.'+secrets.token_urlsafe(16)
            mac=hmac.new(secret.encode(),(actor+'.'+payload).encode(),hashlib.sha256).hexdigest()
            return jsonify(quote=payload+'.'+mac, total_cents=400)
        if stage!='confirm':abort(404)
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or data.get('total_cents')!=400 or not isinstance(data.get('quote'),str):
            return jsonify(error='Нужно подтвердить 4,00 €.'),409
        q=data['quote']
        if not re.fullmatch(r'\d{1,12}\.[A-Za-z0-9_-]{22}\.[0-9a-f]{64}',q):return jsonify(error='Некорректный расчёт.'),409
        payload,mac=q.rsplit('.',1)
        if not hmac.compare_digest(mac,hmac.new(secret.encode(),(actor+'.'+payload).encode(),hashlib.sha256).hexdigest()):
            return jsonify(error='Расчёт принадлежит другой сессии.'),409
        with sqlite3.connect(db) as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT id FROM orders WHERE quote=? AND actor=?',(q,actor)).fetchone()
            if row:return jsonify(order_id=row[0],total_cents=400,paid=False,replayed=True)
            if not 0<=time.time()-int(payload.split('.')[0])<600:return jsonify(error='Обнови расчёт.'),409
            count=c.execute('SELECT count(*) FROM orders').fetchone()[0]
            if count>=25:return jsonify(error='На этом стенде достигнут лимит тестовых заказов.'),409
            oid=c.execute('INSERT INTO orders(actor,quote,cents) VALUES(?,?,400)',(actor,q)).lastrowid
        return jsonify(order_id=oid,total_cents=400,paid=False,replayed=False)
