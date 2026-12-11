"""Genuine Telegram entry only: no order writes, payments or messaging adapters."""
import os,sys,json,hashlib,re,time
from pathlib import Path
from contextlib import contextmanager
import psycopg
from flask import Flask,Response,jsonify,request,render_template_string,send_from_directory
from config import config,DATABASE,RUNTIME,CANDIDATE,SOURCE_CANDIDATE,BOT_ID,ROOT

cfg=config()
PAYLOAD=ROOT/'payload'
sys.path.insert(0,str(ROOT.parent))
from pd_transfer_launch_qa import verified_tester,LaunchDenied
sys.path.insert(0,str(PAYLOAD))
import pd_languages

candidate=(PAYLOAD/'candidate-support-qa.html').read_bytes()
if hashlib.sha256(candidate).hexdigest()!=CANDIDATE:raise RuntimeError('candidate_source_mismatch')
manifest=json.loads((PAYLOAD/'manifest.json').read_text())
for name,digest in manifest.items():
    p=PAYLOAD/name
    if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:raise RuntimeError('pinned_asset_mismatch')
about=json.loads((PAYLOAD/'about-text.json').read_text())
app=Flask(__name__,template_folder=str(PAYLOAD/'templates'),static_folder=None)
app.config['MAX_CONTENT_LENGTH']=8192

@contextmanager
def db():
    with psycopg.connect(cfg['runtime'],options='-c statement_timeout=4000') as conn:
        identity=conn.execute('''SELECT current_database(),current_user,r.rolsuper,r.rolcreatedb,r.rolcreaterole,s.ssl
             FROM pg_roles r JOIN pg_stat_ssl s ON s.pid=pg_backend_pid() WHERE r.rolname=current_user''').fetchone()
        if identity!=(DATABASE,RUNTIME,False,False,False,True):raise RuntimeError('runtime_isolation_failed')
        if conn.execute('SELECT instance,candidate_sha,bot_id FROM pd_entry_marker WHERE singleton').fetchone()!=(cfg['marker'],CANDIDATE,BOT_ID):raise RuntimeError('marker_failed')
        yield conn

def auth():
    raw=request.headers.get('X-Telegram-Init-Data','')
    uid=verified_tester(raw,BOT_ID,cfg['tester'])
    with db() as c:
        tester=c.execute('SELECT label FROM pd_entry_testers WHERE telegram_id=%s AND enabled',(uid,)).fetchone()
        if not tester:raise LaunchDenied('tester_mismatch')
        from urllib.parse import parse_qs
        auth_date=int(parse_qs(raw)['auth_date'][0])
        c.execute('INSERT INTO pd_entry_launches(proof_hash,path,auth_date) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
            (hashlib.sha256(raw.encode()).hexdigest(),request.path,auth_date))
    return uid,tester[0]

@app.before_request
def guard():
    if request.host!=cfg['host']:return '',404
    if request.path!='/qa/readiness' and request.headers.get('X-Forwarded-Proto')!='https':return '',426
    if request.method not in ('GET','HEAD'):
        # Entry acceptance never creates an order or changes a profile.
        try:auth()
        except LaunchDenied:return jsonify(error='telegram_launch_required'),401
        return jsonify(error='entry_qa_read_only',orders_enabled=False,payments_enabled=False),403

@app.errorhandler(LaunchDenied)
def denied(exc):
    return jsonify(error='telegram_launch_required',reason=exc.reason),401

@app.errorhandler(psycopg.Error)
@app.errorhandler(RuntimeError)
def unavailable(exc):
    return jsonify(error='qa_unavailable'),503

@app.after_request
def safe_headers(r):
    r.headers.update({'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff',
        'X-Robots-Tag':'noindex, nofollow','Content-Security-Policy':"default-src 'self';script-src 'self' 'unsafe-inline' https://telegram.org;style-src 'self' 'unsafe-inline';img-src 'self' data: blob:;connect-src 'self';font-src 'self' data:;frame-src 'none';base-uri 'none';form-action 'none';frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"})
    return r

@app.get('/')
@app.get('/mini-passenger-qa/')
def page():
    lang=pd_languages.language()
    rendered=render_template_string(candidate.decode(),pd_lang=lang,pd_ui=pd_languages.UI.get(lang,{}),about_text=about[lang],about_lang=lang)
    parser=pd_languages.Markup(lang);parser.feed(rendered);parser.close()
    return Response(''.join(parser.parts),mimetype='text/html',headers={'X-PD-Candidate-SHA256':CANDIDATE,'X-PD-Source-Candidate-SHA256':SOURCE_CANDIDATE,'Content-Language':lang,'X-PD-QA-Mode':'genuine-telegram-entry-read-only','X-PD-QA-Template-Change':'mapbox-public-token-removed'})

@app.get('/assets/<path:name>')
def asset(name):
    if 'assets/'+name not in manifest:return '',404
    return send_from_directory(PAYLOAD/'assets',name)

@app.get('/qa/readiness')
def readiness():
    with db() as c:
        allowed=c.execute('SELECT count(*) FROM pd_entry_testers WHERE enabled').fetchone()[0]
        readonly=c.execute("SELECT NOT has_table_privilege(current_user,'pd_entry_orders','INSERT,UPDATE,DELETE')").fetchone()[0]
        observed=c.execute('SELECT EXISTS(SELECT 1 FROM pd_entry_launches)').fetchone()[0]
    return jsonify(database_isolated=True,database_tls_verified=True,telegram_auth_required=True,
        telegram_testers_allowlisted=allowed==1,candidate_sha256=CANDIDATE,source_candidate_sha256=SOURCE_CANDIDATE,template_change='mapbox-public-token-removed',sms=False,payments=False,
        notifications=False,orders_enabled=False,orders_read_only=readonly,signature_scheme='Telegram-Ed25519',auth_max_age_seconds=900,
        genuine_signed_launch_observed=observed)

@app.get('/api/me')
def me():
    uid,label=auth()
    return jsonify(id=uid,registered=True,phone_verified=False,name=label,phone='+12025550101',admin=False,
        role='passenger',profile={'email':'qa@example.invalid','home_city':'QA','preferences':'','saved_addresses':{}},pending_reviews=[],qa_entry_only=True)

@app.get('/api/orders')
def orders():
    uid,_=auth()
    with db() as c:
        rows=c.execute('SELECT id,origin,destination,status,trip_date,trip_time,price FROM pd_entry_orders WHERE telegram_id=%s ORDER BY id DESC LIMIT 30',(uid,)).fetchall()
    return jsonify(orders=[dict(zip(('id','origin','destination','status','trip_date','trip_time','price'),r)) for r in rows])

@app.get('/api/pilot-card')
@app.get('/api/pilot-card/photo')
def pilot_card():
    uid,_=auth();raw=request.args.get('order_id')
    if raw is not None and (not raw.isdecimal() or not 0<int(raw)<2**53):return jsonify(error='invalid_order_id'),400
    if request.path.endswith('/photo') and raw is None:return '',400
    with db() as c:
        values=[uid];where='o.telegram_id=%s'
        if raw is not None:where+=' AND o.id=%s';values.append(int(raw))
        rows=c.execute('SELECT o.id,p.name,p.vehicle,p.vehicle_year,p.plate,p.photo,p.photo_type FROM pd_entry_orders o JOIN pd_entry_assigned_pilots p ON p.order_id=o.id WHERE '+where,values).fetchall()
    if request.path.endswith('/photo'):
        if not rows or rows[0][5] is None or rows[0][6] not in ('image/jpeg','image/png'):return '',404
        return Response(bytes(rows[0][5]),mimetype=rows[0][6])
    cards=[dict(order_id=r[0],pilot=dict(zip(('name','vehicle','vehicle_year','plate'),r[1:5]))) for r in rows]
    if raw is not None:return jsonify(cards[0]) if cards else (jsonify(error='Водитель пока не назначен'),404)
    return jsonify(cards=cards)

@app.get('/api/app-controls')
def controls():
    auth();return jsonify(accepting=False,payments=[],ready_payments={},payment_mode='disabled',
        message='Закрытая проверка входа Telegram. Создание заказов отключено.',settings={'booking':False})

@app.get('/api/pilot-info')
def no_public_pilot():
    auth();return jsonify(pilot=None)

@app.get('/api/<path:other>')
def unsupported(other):
    auth();return jsonify(error='unsupported_in_entry_qa'),403

application=app
