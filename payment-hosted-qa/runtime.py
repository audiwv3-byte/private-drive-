"""Runtime for a distinct, pre-provisioned QA logical PostgreSQL database."""
import json,os,re,hashlib,hmac
from contextlib import contextmanager
from urllib.request import Request,urlopen,build_opener,HTTPRedirectHandler
from urllib.parse import urlencode
import certifi,psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from hosted_app import app_for, HOST, SID, BOT

DATABASE='pd_mini_payment_qa_20261211'
RUNTIME='pd_mini_payment_qa_runtime'
EXPECTED_HOST='dpg-dc00pubm8hqs7397rblg-a.frankfurt-postgres.render.com'
FLAGS={'PD_MINI_PAYMENT_QA':'1','PD_PAYMENT_MODE':'sandbox','PD_NATIVE_SMS_LIVE':'NO','PD_NOTIFICATIONS':'disabled'}

def validated(env):
    if any(env.get(k)!=v for k,v in FLAGS.items()):raise RuntimeError('qa_flags')
    if any(env.get(k) for k in ('DATABASE_URL','STRIPE_SECRET_KEY','BOT_TOKEN','TWILIO_AUTH_TOKEN','PD_ENTRY_BOOTSTRAP_DATABASE_URL','PD_PAYMENT_BOOTSTRAP_DATABASE_URL')):
        raise RuntimeError('unexpected_unisolated_credentials')
    dsn=conninfo_to_dict(env.get('PD_PAYMENT_QA_DSN',''))
    if (set(dsn)-{'host','port','user','dbname','password','sslmode','sslrootcert','connect_timeout'} or
        tuple(dsn.get(k) for k in ('host','port','user','dbname','sslmode'))!=(EXPECTED_HOST,'5432',RUNTIME,DATABASE,'verify-full') or
        not dsn.get('password')):raise RuntimeError('dedicated_database_required')
    dsn.update(sslrootcert=certifi.where(),connect_timeout=8)
    host=env.get('RENDER_EXTERNAL_HOSTNAME','')
    marker=env.get('PD_PAYMENT_INSTANCE','')
    tester=env.get('PD_PAYMENT_TESTER_ID','')
    key=env.get('PD_PAYMENT_STRIPE_TEST_KEY','')
    if (not re.fullmatch(HOST,host) or not re.fullmatch(r'[A-Za-z0-9+/=_-]{32,100}',marker) or
        not re.fullmatch(r'[1-9][0-9]{0,15}',tester) or not re.fullmatch(r'(?:rk|sk)_test_[A-Za-z0-9_]+',key)):
        raise RuntimeError('dedicated_configuration_required')
    return host,marker,int(tester),key,make_conninfo(**dsn)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class StripeSandbox:
    def __init__(self,key):
        if not re.fullmatch(r'(?:rk|sk)_test_[A-Za-z0-9_]+',key):raise RuntimeError('no_live_key')
        self.key=key
    def _call(self,path,params=None,idempotency=None):
        headers={'Authorization':'Bearer '+self.key,'Stripe-Version':'2026-11-18.endive'}
        if params is not None:headers['Content-Type']='application/x-www-form-urlencoded'
        if idempotency is not None: headers['Idempotency-Key']=idempotency
        req=Request('https://api.stripe.com/v1/checkout/sessions'+path,
            urlencode(params).encode() if params is not None else None,headers)
        with build_opener(NoRedirect()).open(req,timeout=12) as res:
            data=res.read(262145)
            if len(data)>262144:raise RuntimeError('sandbox_response_limit')
            return json.loads(data)
    def create(self,d):
        p={k:d[k] for k in ('mode','success_url','cancel_url','client_reference_id')}
        p.update({f'metadata[{k}]':v for k,v in d['metadata'].items()})
        price=d['line_items'][0]['price_data']
        p.update({'allowed_payment_method_types[0]':'card','line_items[0][price_data][currency]':price['currency'],
            'line_items[0][price_data][unit_amount]':price['unit_amount'],'line_items[0][quantity]':1,
            'line_items[0][price_data][product_data][name]':'PRIVATE DRIVE dedicated sandbox trip'})
        return self._call('',p,d['idempotency_key']+':endive-card-v2')
    def fetch(self,session):
        if not SID.fullmatch(session):raise RuntimeError('not_a_sandbox_session')
        return self._call('/'+session)

def make_application(env):
    host,marker,tester,key,dsn=validated(env)
    @contextmanager
    def tx():
        with psycopg.connect(dsn) as c:
            if c.execute('SELECT current_database(),current_user,ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()').fetchone()!=(DATABASE,RUNTIME,True):
                raise RuntimeError('qa_db_identity')
            if c.execute('SELECT instance,bot_id,tester FROM public.pd_payment_lab_marker WHERE singleton').fetchone()!=(marker,BOT,tester):
                raise RuntimeError('qa_marker')
            yield c
    if env.get('PD_PAYMENT_INTEGRATED_QA')=='1':
        from integrated_app import create_integrated
        with tx() as c:
            binding=c.execute('SELECT endpoint_id,signing_secret_fingerprint FROM pd_integrated_webhook_config WHERE singleton').fetchone()
        secret=env.get('PD_PAYMENT_MANUAL_WEBHOOK_SECRET','')
        if (not binding or binding[0]!=env.get('PD_PAYMENT_MANUAL_WEBHOOK_ID') or
            not re.fullmatch(r'whsec_[A-Za-z0-9_]+',secret) or
            not hmac.compare_digest(binding[1],hashlib.sha256(secret.encode()).hexdigest())):
            raise RuntimeError('integrated_webhook_required')
        return create_integrated(host,tester,tx,key,marker,secret)
    return app_for(host,tester,tx,StripeSandbox(key),test_key=key)

def create():
    try:return make_application(os.environ)
    except Exception:raise SystemExit('PAYMENT_QA_CONFIGURATION_BLOCKED') from None
