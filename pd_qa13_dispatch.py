"""Read-only QA service. No driver, payment, SMS, or production imports."""
import hmac,os,re,json,urllib.request
from flask import Flask,request,abort
app=Flask(__name__,static_folder=None)
feed_host=os.environ['QA13_SITE']
reader=os.environ['QA13_READ']
viewer=os.environ['QA13_VIEW']
if (not re.fullmatch(r'pd13-site-[a-z0-9-]+\.onrender\.com',feed_host) or reader==viewer
    or not all(re.fullmatch('[a-f0-9]{64}',k) for k in (reader,viewer))):
    raise RuntimeError("Invalid QA settings")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

@app.get('/healthz')
def ready():
    return 'ready'

@app.get('/dispatch/live/orders')
def read():
    if not hmac.compare_digest(request.headers.get('Authorization','').encode(),('Bearer '+viewer).encode()):
        abort(401)
    try:
        return {'orders':load_rows()},200,{'Cache-Control':'no-store'}
    except Exception:
        return {'error':'feed_unavailable'},503,{'Cache-Control':'no-store'}

def load_rows():
    req=urllib.request.Request('https://'+feed_host+'/qa/feed',headers={'Authorization':'Bearer '+reader})
    with urllib.request.build_opener(NoRedirect).open(req,timeout=16) as res:
        rows=json.loads(res.read(65536))['orders']
    fields='uuid id origin destination trip_date trip_time source status preference'.split()
    return [{k:r[k] for k in fields} for r in rows if r['status']=='Новая']

# Separate temporary tester identity. Do not treat it as Telegram or phone proof.
from flask import redirect,session,render_template_string
from datetime import timedelta
import time,hashlib,secrets
app.secret_key=secrets.token_bytes(32)
app.config.update(SESSION_COOKIE_NAME='__Host-pd14',SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_SAMESITE='Strict',SESSION_COOKIE_HTTPONLY=True,
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30))
role='passenger' if 'writer' in globals() else 'dispatcher'
host='pd13-'+('site' if role=='passenger' else 'dispatch')+'-q7j26.onrender.com'
def page(title,body,**values):
    return render_template_string("""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{{title}}</title>
<style>*{box-sizing:border-box}body{background:#12100e;color:#fff4db;font:16px/1.5 system-ui;margin:0;padding:24px 16px}
main{max-width:480px;margin:6vh auto;background:#231f1a;border:1px solid #665438;border-radius:22px;padding:24px}
h1{font-size:25px}small{color:#e8c68a;letter-spacing:.1em}input,button,a{font:inherit;border:1px solid #887555;border-radius:12px;width:100%;display:block;padding:12px;margin:14px 0}
input{background:#151412;color:white}button,a{text-align:center;background:#f4d396;color:#201a12;text-decoration:none;cursor:pointer}
.logout{background:none;color:#ebcf99}article{padding:10px 0;border-top:1px solid #76634d}</style>
<main><small>PRIVATE DRIVE · QA</small><h1>{{title}}</h1>"""+body+"""
<p>Только тестовые данные. Без водителей, SMS и списаний.</p>
{% if session.get('tester') %}<form action="/logout" method="post"><button class="logout">Выйти</button></form>{% endif %}</main></html>""",title=title,**values)

@app.after_request
def no_cache(response):
    response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'same-origin',
      'Content-Security-Policy':"default-src 'self'; connect-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"})
    return response

@app.before_request
def check_ui():
    if request.path in ('/healthz','/qa/api/orders','/qa/feed','/dispatch/live/orders'):
        return
    if request.host!=host or request.headers.get('X-Forwarded-Proto',request.scheme)!='https':
        abort(403)
    if request.method=='POST' and request.headers.get('Origin')!='https://'+host:
        abort(403)
    if time.time()>=int(os.environ.get('QA14_UNTIL','0')):
        abort(410)
    if request.path!='/' and session.get('tester')!=role:
        abort(401)

@app.route('/',methods=['GET','POST'])
def login():
    if request.method=='POST':
        code=request.form.get('code','')
        expected=os.environ.get('QA14_DIGEST','')
        digest=hashlib.sha256(code.encode()).hexdigest()
        if not any(hmac.compare_digest(digest,x) for x in expected.split(',')):
            abort(401)
        session.clear()
        session.permanent=True
        session['tester']=role
        session['identity']=digest
    if session.get('tester')==role:
        return redirect('/order-map.html?mode=preorder' if role=='passenger' else '/new',303)
    return page('Пассажир' if role=='passenger' else 'Диспетчер',"""<form method="post"><label>Код тестировщика<input required type="password" name="code" autocomplete="off"></label><button>Войти</button></form>""")

@app.post('/logout')
def logout():
    session.clear()
    return redirect('/',303)

@app.get('/new')
def dashboard():
    try:
        rows=load_rows()
    except Exception:
        return page('Очередь временно недоступна','<a href="/new">Повторить</a>'),503
    return page('Новые',"""{% for r in rows %}<article><strong>Сайт · {{r.id}}</strong>
    <p>{{r.origin}} → {{r.destination}}</p>{{r.trip_date}} · {{r.trip_time}}
    <p>Пожелание по оплате · {{r.preference or 'Без предпочтения'}}</p>
    {{r.status}} · Не оплачено</article>{% else %}Заявок пока нет{% endfor %}
    <a href="/new">Обновить</a>""",rows=rows)
