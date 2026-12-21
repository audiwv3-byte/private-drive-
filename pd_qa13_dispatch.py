"""Read-only QA service. No driver, payment, SMS, or production imports."""
import hmac,os,re,json,urllib.request
from flask import Flask,request,abort
app=Flask(__name__,static_folder=None)
host=os.environ['QA13_SITE']
reader=os.environ['QA13_READ']
viewer=os.environ['QA13_VIEW']
if (not re.fullmatch(r'pd13-site-[a-z0-9-]+\.onrender\.com',host) or reader==viewer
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
    req=urllib.request.Request('https://'+host+'/qa/feed',headers={'Authorization':'Bearer '+reader})
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=18) as res:
            rows=json.loads(res.read(65536))['orders']
        fields='uuid id origin destination trip_date trip_time source status'.split()
        clean=[{k:r[k] for k in fields} for r in rows if r['status']=='Новая']
        return {'orders':clean},200,{'Cache-Control':'no-store'}
    except Exception:
        return {'error':'feed_unavailable'},503,{'Cache-Control':'no-store'}
