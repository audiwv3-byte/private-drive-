"""Hosted acceptance harness, not a production booking server."""
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4, UUID
from urllib.parse import urlsplit
from flask import Flask, request, jsonify, send_from_directory
from payment_boundary import Quote, Denied, checkout_request
from pd_transfer_launch_qa import LaunchDenied, verified_tester

HOST=r'private-drive-mini-payment-qa(?:-[a-z0-9]{4})?\.onrender\.com'
BOT=9147496156
CENTS=11000
PATH='/payment-qa'
MEDIA=Path(__file__).parent
SID=re.compile(r'cs_test_[a-zA-Z0-9_]{8,190}')
TABLE='public.pd_payment_lab_order'

def app_for(host,tester,tx,provider,*,test_key,verify=verified_tester):
    if not re.fullmatch(HOST,host) or type(tester) is not int or tester<1:
        raise RuntimeError('invalid_dedicated_payment_qa_target')
    if not re.fullmatch(r'(?:rk|sk)_test_[A-Za-z0-9_]+',test_key):
        raise RuntimeError('stripe_test_credentials_required')
    app=Flask(__name__,static_folder=None)
    app.config['MAX_CONTENT_LENGTH']=8192
    origin='https://'+host
    def owned(c):
        return c.execute('SELECT oid,confirmed,session,paid FROM '+TABLE+' WHERE slot=1 FOR UPDATE').fetchone()
    def valid_session(s,oid):
        return (s.get('livemode') is False and s.get('mode')=='payment' and
            SID.fullmatch(s.get('id','')) and s.get('amount_total')==CENTS and
            s.get('currency')=='eur' and s.get('client_reference_id')==str(oid) and
            s.get('metadata',{}).get('pd_order_id')==str(oid) and
            s.get('metadata',{}).get('pd_flow')=='mini_entry_qa')

    @app.after_request
    def headers(r):
        r.headers.update({'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer',
            'X-Content-Type-Options':'nosniff','X-Robots-Tag':'noindex,nofollow',
            'Content-Security-Policy':"default-src 'none'; script-src 'self' https://telegram.org; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors https://web.telegram.org https://*.telegram.org"})
        return r

    @app.before_request
    def require_test_user():
        if request.path=='/healthz': return
        if request.host!=host or request.headers.get('X-Forwarded-Proto')!='https': return '',404
        if not request.path.startswith(PATH+'/api/'):return
        try:
            if verify(request.headers.get('X-Telegram-Init-Data',''),BOT,tester)!=tester:raise LaunchDenied()
        except LaunchDenied:
            return jsonify(error='telegram_launch_required'),401
        if request.method=='POST' and (request.headers.get('Origin')!=origin or request.get_json(silent=True)!={}):
            return jsonify(error='empty_same_origin_json_required'),403

    @app.get('/healthz')
    def health():
        try:
            with tx(): pass
            return jsonify(ready=True,test_only=True,real_charges=False)
        except Exception:
            return jsonify(ready=False),503

    @app.get(PATH+'/')
    def home(): return send_from_directory(MEDIA,'index.html')
    @app.get(PATH+'/app.js')
    def js(): return send_from_directory(MEDIA,'app.js')
    @app.get(PATH+'/app.css')
    def css(): return send_from_directory(MEDIA,'app.css')

    @app.get(PATH+'/api/order')
    def state():
        with tx() as c: row=owned(c)
        if not row:return jsonify(order=None)
        oid,confirmed,sid,paid=row
        if sid and not paid:
            try: s=provider.fetch(sid)
            except Exception: return jsonify(error='sandbox_status_unavailable'),503
            if (s.get('id')==sid and valid_session(s,oid) and s.get('status')=='complete'
                    and s.get('payment_status')=='paid'):
                with tx() as c:
                    paid=c.execute('UPDATE '+TABLE+' SET paid=true WHERE oid=%s AND session=%s AND confirmed RETURNING paid',(oid,sid)).fetchone()==(True,)
        return jsonify(order={'server_status':'assigned','qa_confirmed':confirmed,'qa_simulated_paid':paid,'price':'110,00'})

    @app.post(PATH+'/api/order')
    def order():
        with tx() as c:
            created=c.execute('INSERT INTO '+TABLE+' (slot,oid) VALUES(1,%s) ON CONFLICT(slot) DO NOTHING RETURNING oid',(uuid4(),)).fetchone()
        return jsonify(created=True,replayed=not bool(created),price='110,00',assigned_fixture=True)

    @app.post(PATH+'/api/confirm')
    def confirm():
        with tx() as c:
            updated=c.execute('UPDATE '+TABLE+' SET confirmed=true WHERE slot=1 RETURNING oid').fetchone()
        if not updated:return jsonify(error='no_test_order'),404
        return jsonify(confirmed=True)

    @app.post(PATH+'/api/checkout')
    def checkout():
        with tx() as c: row=owned(c)
        if not row:return jsonify(error='no_test_order'),404
        oid,confirmed,sid,paid=row
        if not confirmed or paid:return jsonify(error='checkout_unavailable'),409
        quote=Quote(oid,tester,CENTS,'qa-only-fixture','assigned',confirmed)
        try:
            details=checkout_request(quote,tester,None,test_key,origin)
            s=provider.create(details)
            u=urlsplit(s.get('url') or '')
            if (not valid_session(s,oid) or u.scheme!='https' or u.netloc!='checkout.stripe.com' or
                u.path not in ('/c/pay/'+s['id'],'/g/pay/'+s['id'])): raise Denied('sandbox_response_mismatch')
        except Exception:
            return jsonify(error='stripe_test_checkout_unavailable'),503
        with tx() as c:
            bound=c.execute('UPDATE '+TABLE+' SET session=%s WHERE oid=%s AND confirmed AND NOT paid AND (session IS NULL OR session=%s) RETURNING oid',(s['id'],oid,s['id'])).fetchone()
        if bound is None:return jsonify(error='test_order_changed'),409
        return jsonify(checkout_url=s['url'],sandbox_only=True)
    return app
