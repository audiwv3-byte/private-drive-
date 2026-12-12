"""One persistent, manually assigned Telegram/Sandbox trip; synthetic QA only.

Reuses the existing passenger candidate and dispatcher template. No order is
auto-assigned and no browser return or Stripe GET may mark an order paid.
"""
import base64,hashlib,hmac,json,re,secrets,time,sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4,UUID
from urllib.parse import urlsplit
from flask import Flask,Response,jsonify,request,render_template_string,send_from_directory,session,redirect
from pd_transfer_launch_qa import verified_tester,LaunchDenied
from hosted_app import HOST,BOT,SID
from route_pricing import ExistingRoutePricing,route_hash,route_input

MEDIA=Path(__file__).with_name('integrated')
FLOW='mini_integrated_qa_v1'
PILOT='qa-integrated-pilot'
STATUS={'requested':'Новая','assigned':'Новая','approaching':'Подтверждена','arrived':'Подтверждена','underway':'В пути','finished':'Выполнена'}
CANDIDATE='c1e23e112c4f2c263d453109c15001c680c80679181f156add4123838060972b'

class Rejected(Exception):
    def __init__(self,reason,status=409):self.reason,self.status=reason,status

def checked_event(raw,signature,secret):
    import stripe
    try:event=stripe.Webhook.construct_event(raw,signature,secret,tolerance=300).to_dict()
    except (ValueError,stripe.SignatureVerificationError):raise Rejected('invalid_stripe_signature',400)
    if event.get('livemode') is not False:raise Rejected('live_event_forbidden',400)
    if event.get('type') not in ('checkout.session.completed','checkout.session.async_payment_succeeded'):return None
    obj=event.get('data',{}).get('object',{})
    meta=obj.get('metadata') or {}
    if meta.get('pd_flow')!=FLOW:return None
    try:oid=UUID(meta.get('pd_order_id',''))
    except (ValueError,TypeError):raise Rejected('invalid_event_order',400)
    if (not re.fullmatch(r'evt_[A-Za-z0-9]+',event.get('id','')) or obj.get('livemode') is not False or
        obj.get('mode')!='payment' or obj.get('payment_status')!='paid' or obj.get('currency')!='eur' or
        type(obj.get('amount_total')) is not int or not 0<obj['amount_total']<=100000000 or
        not SID.fullmatch(obj.get('id','')) or obj.get('client_reference_id')!=str(oid) or
        not re.fullmatch(r'pi_[A-Za-z0-9]+',obj.get('payment_intent') or '')):
        raise Rejected('unmatched_sandbox_payment',409)
    return event,oid,obj

class IntegratedStripe:
    def __init__(self,key):
        import stripe
        if not re.fullmatch(r'(?:rk|sk)_test_[A-Za-z0-9_]+',key):raise RuntimeError('test_key_required')
        self.client=stripe.StripeClient(key,stripe_version='2026-11-18.endive',max_network_retries=1)
    def create(self,oid,origin,idempotency,*,cents,return_state):
        suffix=''.join(chr(97+int(v,16)) for v in oid.hex[:8])
        params=dict(mode='payment',client_reference_id=str(oid),
            integration_identifier='private_drive_qa_'+suffix,
            metadata={'pd_order_id':str(oid),'pd_flow':FLOW},
            success_url=origin+'/payment-qa/return?state='+return_state,
            cancel_url=origin+'/payment-qa/return?state='+return_state+'&result=cancel',
            allowed_payment_method_types=['card'],
            line_items=[{'price_data':{'currency':'eur','unit_amount':cents,'product_data':{'name':'PRIVATE DRIVE — QA trip'}},'quantity':1}])
        return self.client.v1.checkout.sessions.create(params,options={'idempotency_key':idempotency}).to_dict()

def create_integrated(host,tester,tx,key,marker,webhook_secret,*,provider=None,verify=verified_tester,pricing=None):
    if not re.fullmatch(HOST,host) or len(marker)<32 or not re.fullmatch(r'whsec_[A-Za-z0-9_]+',webhook_secret):
        raise RuntimeError('integrated_qa_configuration')
    manifest=json.loads((MEDIA/'manifest.json').read_text())
    for name,digest in manifest.items():
        if hashlib.sha256((MEDIA/name).read_bytes()).hexdigest()!=digest:raise RuntimeError('integrated_asset_hash')
    if manifest['candidate.html']!=CANDIDATE:raise RuntimeError('candidate_hash')
    sys.path.insert(0,str(MEDIA))
    import pd_languages
    about=json.loads((MEDIA/'about-text.json').read_text(encoding='utf-8'))
    app=Flask(__name__,static_folder=None,template_folder=str(MEDIA/'templates'))
    app.secret_key=marker
    app.config.update(MAX_CONTENT_LENGTH=65536,SESSION_COOKIE_NAME='pd_integrated_qa',SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=True,SESSION_COOKIE_SAMESITE='Strict')
    origin='https://'+host
    provider=provider or IntegratedStripe(key)
    pricing=pricing or ExistingRoutePricing()
    def db():return tx()
    def identify():
        raw=request.headers.get('X-Telegram-Init-Data','')
        if raw:
            try:uid=verify(raw,BOT,tester)
            except LaunchDenied:raise Rejected('telegram_launch_required',401)
            if uid!=tester:raise Rejected('tester_not_allowed',401)
            return uid
        if session.get('uid')==tester and 0<=time.time()-session.get('issued',0)<=900:return tester
        raise Rejected('telegram_launch_required',401)
    def role(name):
        identify()
        if name not in session.get('roles',[]):raise Rejected('qa_role_required',403)
    def csrf():
        value=session.get('csrf')
        if not value:value=secrets.token_urlsafe(32);session['csrf']=value
        return value
    def form_guard():
        if not hmac.compare_digest(session.get('csrf','_'),request.form.get('csrf','')):raise Rejected('csrf_required',403)
    def audit(c,oid,actor,action,details=None):
        c.execute('INSERT INTO pd_integrated_audit(order_id,actor,action,details) VALUES(%s,%s,%s,%s::jsonb)',
            (oid,actor,action,json.dumps(details or {})))
    def owned(c,n=None,oid=None,lock=False):
        query='SELECT ui_id,id,owner,payload,status,pilot,confirmed,paid,cents FROM pd_integrated_orders WHERE owner=%s'
        vals=[identify()]
        if n is not None:query+=' AND ui_id=%s';vals.append(n)
        if oid is not None:query+=' AND id=%s';vals.append(oid)
        query+=' ORDER BY ui_id DESC LIMIT 1'+(' FOR UPDATE' if lock else '')
        r=c.execute(query,vals).fetchone()
        if not r:raise Rejected('order_not_found',404)
        return r
    def row_json(r):
        n,oid,uid,p,status,pilot,confirmed,paid,cents=r
        return dict(id=n,order_id=n,dispatch_order_id=str(oid),origin=p['origin'],destination=p['destination'],
            trip_date=p['trip_date'],trip_time=p['trip_time'],status=STATUS[status],server_status=status,
            price=f'{cents/100:.2f}',payment_method='Банковская карта · Stripe Sandbox',
            payment_status='Оплачено' if paid else 'Не оплачено',payment_provider='stripe_sandbox',
            qa_confirmed=confirmed,qa_simulated_paid=False,paid=paid,assigned=bool(pilot))
    @app.errorhandler(Rejected)
    def denied(e):
        readable={'route_quote_required':'Сначала рассчитайте выбранный маршрут.',
            'route_quote_mismatch':'Маршрут изменился. Рассчитайте стоимость заново.',
            'route_quote_expired':'Расчёт устарел. Рассчитайте стоимость заново.'}
        return jsonify(error=readable.get(e.reason,e.reason),error_code=e.reason),e.status
    @app.before_request
    def guard():
        if request.path!='/healthz' and (request.host!=host or request.headers.get('X-Forwarded-Proto')!='https'):return '',404
        if request.method not in ('GET','HEAD') and request.path!='/payment-qa/stripe-events':
            if request.headers.get('Origin')!=origin:raise Rejected('same_origin_required',403)
    @app.after_request
    def headers(r):
        r.headers.update({'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff',
            'X-Robots-Tag':'noindex,nofollow','Content-Security-Policy':"default-src 'self';script-src 'self' 'unsafe-inline' https://telegram.org;style-src 'self' 'unsafe-inline';img-src 'self' data: blob:;font-src 'self' data:;connect-src 'self';frame-src 'none';base-uri 'none';form-action 'self';frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"})
        if request.endpoint == 'page':
            r.headers['Content-Security-Policy'] = r.headers['Content-Security-Policy'].replace(
                "img-src 'self' data: blob:;", "img-src 'self' data: blob: https://tile.openstreetmap.org;")
        return r
    @app.get('/healthz')
    def health():
        with db() as c:
            if c.execute('SELECT version FROM pd_integrated_marker WHERE singleton').fetchone()!=(1,):return jsonify(ready=False),503
        return jsonify(ready=True,test_only=True,real_charges=False,integrated=True,manual_assignment=True,
            webhook_required=True,payment_poll_can_settle=False,sms=False,notifications=False,candidate_sha256=CANDIDATE)
    @app.get('/payment-qa/')
    def page():
        # Older Checkout sessions returned here without an order locator.
        # Keep their URLs usable, without guessing or creating a trip.
        if request.args.get('payment') in ('return','cancel'):
            return return_page()
        lang=pd_languages.language()
        text=render_template_string((MEDIA/'candidate.html').read_text(encoding='utf-8'),pd_lang=lang,
            pd_ui=pd_languages.UI.get(lang,{}),about_text=about[lang],about_lang=lang)
        parser=pd_languages.Markup(lang);parser.feed(text);parser.close()
        return Response(''.join(parser.parts).replace('</body>','<script src="/integrated/bridge.js"></script></body>'),
            mimetype='text/html',headers={'X-PD-Candidate-SHA256':CANDIDATE,'X-PD-QA-Integration':'manual-dispatch-stripe-webhook'})
    @app.get('/payment-qa/return')
    def return_page():
        # Public generic handoff only. Never read or mutate an order here.
        state=request.args.get('state','')
        if not re.fullmatch(r'trip_[A-Za-z0-9_-]{32}',state):state='trips'
        link='https://t.me/Privatdraivbot/paymentqa?startapp='+state
        return Response('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Вернуться к поездке · PRIVATE DRIVE</title><link rel="stylesheet" href="/assets/pd-black-gold.css">'
            '<main style="padding:24px;max-width:600px;margin:auto"><h1>Вернуться к поездке</h1>'
            '<p>Откройте поездку в Telegram. Статус оплаты проверит сервер.</p>'
            '<a id="returnToTrip" href="'+link+'">Вернуться к поездке</a></main>'
            '<script src="/integrated/return.js"></script></html>',mimetype='text/html')
    @app.get('/integrated/return.js')
    def return_script():return send_from_directory(MEDIA,'return.js')
    @app.post('/integrated/resume')
    def resume():
        uid=identify();body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'start_param'}:raise Rejected('invalid_return_locator',400)
        state=body.get('start_param','')
        raw=request.headers.get('X-Telegram-Init-Data','')
        if not raw:raise Rejected('telegram_launch_required',401)
        from urllib.parse import parse_qs
        signed=parse_qs(raw).get('start_param',[])
        if not isinstance(state,str) or signed!=[state] or not re.fullmatch(r'trip_[A-Za-z0-9_-]{32}',state):raise Rejected('invalid_return_locator',400)
        with db() as c:
            found=c.execute('SELECT order_id,expires_at>clock_timestamp() FROM pd_integrated_returns WHERE token_hash=%s AND owner=%s',
                (hashlib.sha256(state.encode()).hexdigest(),uid)).fetchone()
            if not found:raise Rejected('order_not_found',404)
            if not found[1]:raise Rejected('return_locator_expired',410)
            r=owned(c,oid=found[0])
        return jsonify(order=row_json(r))
    @app.get('/qa/orders/by-uuid/<uuid:oid>')
    def resume_existing(oid):
        with db() as c:r=owned(c,oid=oid)
        return jsonify(order=row_json(r))
    @app.get('/assets/<path:name>')
    def asset(name):
        if 'assets/'+name not in manifest:return '',404
        return send_from_directory(MEDIA/'assets',name)
    @app.get('/pd-logo-transparent.png')
    def logo():return send_from_directory(MEDIA/'assets','private-drive-logo-transparent-v1.png')
    @app.get('/integrated/bridge.js')
    def bridge():return send_from_directory(MEDIA,'bridge.js')
    @app.post('/integrated/session')
    def bootstrap_session():
        uid=identify();body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'role'} or body['role'] not in ('passenger','dispatcher','driver'):raise Rejected('invalid_qa_role',400)
        if not request.headers.get('X-Telegram-Init-Data') and not hmac.compare_digest(session.get('csrf','_'),request.headers.get('X-QA-CSRF','')):
            raise Rejected('csrf_required',403)
        if request.headers.get('X-Telegram-Init-Data'):
            from urllib.parse import parse_qs
            session['issued']=int(parse_qs(request.headers['X-Telegram-Init-Data'])['auth_date'][0])
        session['uid']=uid;session['roles']=list(set(session.get('roles',[]))|{body['role']})
        return jsonify(csrf=csrf(),url={'passenger':'/payment-qa/','dispatcher':'/dispatch','driver':'/qa-driver'}[body['role']])
    @app.get('/api/me')
    def me():
        uid=identify()
        return jsonify(id=uid,registered=True,phone_verified=False,name='QA Passenger',phone='+12025550101',admin=False,
            role='passenger',profile={'email':'qa@example.invalid','home_city':'QA','preferences':'','saved_addresses':{}},pending_reviews=[])
    @app.get('/api/app-controls')
    def controls():
        identify();return jsonify(accepting=True,payments=['bank'],ready_payments={'bank':True},payment_mode='sandbox',
            settings={'booking':True,'transfer':True,'taxi':True,'bank':True,'cash':False,'crypto':False})
    @app.post('/api/register')
    def register_fixture():
        identify();p=request.get_json(silent=True)
        if p!={'name':'QA Passenger','phone':'+12025550101'}:raise Rejected('synthetic_profile_required',400)
        return jsonify(ok=True,registered=True,name='QA Passenger',phone='+12025550101')
    @app.get('/api/payment-methods')
    def methods():identify();return jsonify(methods=['Банковский перевод'],payments=['bank'],payment_mode='sandbox',sandbox_only=True)
    @app.post('/api/route')
    def quote():
        identify();d=request.get_json(silent=True) or {}
        try:
            digest=route_hash(d);q=pricing.calculate(d)
        except (ValueError,TypeError):raise Rejected('invalid_route',400)
        except Exception:return jsonify(available=False,error='route_quote_unavailable',message='Расчёт недоступен. Попробуйте позже; заявка и оплата не создаются.'),503
        qid=uuid4()
        with db() as c:
            c.execute("INSERT INTO pd_integrated_quotes(id,owner,route_hash,route_input,snapshot,cents,currency,expires_at) VALUES(%s,%s,%s,%s::jsonb,%s::jsonb,%s,'eur',clock_timestamp()+interval '10 minutes')",
                (qid,identify(),digest,json.dumps(route_input(d),ensure_ascii=False),json.dumps(q,ensure_ascii=False),q['cents']))
        return jsonify(**q,quote_id=str(qid),quote_expires_in=600,qa=True)
    @app.post('/api/map/reverse')
    def reverse_map_point():
        identify()
        try:result=pricing.reverse(request.get_json(silent=True))
        except (ValueError,TypeError):raise Rejected('invalid_map_point',400)
        except Exception:raise Rejected('map_reverse_unavailable',503)
        return jsonify(result)
    @app.post('/api/order')
    def order():
        uid=identify();p=request.get_json(silent=True)
        allowed={'quote_id','request_key','ride_service','origin','destination','trip_date','trip_time','roundtrip','passengers','luggage','details','extras','payment_method','stop_address','stops','origin_coordinates','destination_coordinates'}
        if not isinstance(p,dict) or set(p)-allowed or p.get('ride_service') not in ('transfer','taxi'):
            raise Rejected('invalid_booking',400)
        try:
            if not re.fullmatch(r'[A-Za-z0-9_-]{16,80}',p.get('request_key','')):raise ValueError()
            datetime.strptime(p['trip_date'],'%d.%m.%Y');datetime.strptime(p['trip_time'],'%H:%M')
            if len(json.dumps(p))>8192:raise ValueError()
        except (ValueError,TypeError,KeyError):raise Rejected('invalid_booking',400)
        digest=hashlib.sha256(json.dumps({k:v for k,v in p.items() if k!='quote_id'},sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        with db() as c:
            c.execute('SELECT pg_advisory_xact_lock(%s)',(uid,))
            old=c.execute('SELECT ui_id,id,body_hash,cents FROM pd_integrated_orders WHERE owner=%s AND request_key=%s',(uid,p['request_key'])).fetchone()
            if old:
                if old[2]!=digest:raise Rejected('request_conflict')
                audit(c,old[1],'passenger','order_retry')
                return jsonify(ok=True,order_id=old[0],dispatch_order_id=str(old[1]),replayed=True,price=f'{old[3]/100:.2f}')
            if c.execute("SELECT 1 FROM pd_integrated_orders WHERE owner=%s AND status<>'finished'",(uid,)).fetchone():raise Rejected('active_order_exists')
            try:qid=UUID(p.get('quote_id',''));rh=route_hash(p)
            except (ValueError,TypeError):raise Rejected('route_quote_required',409)
            # Quotes are immutable to the runtime (SELECT/INSERT only). The
            # owner advisory lock already serializes creation/retries; a row
            # lock here would unnecessarily require UPDATE permission.
            q=c.execute('SELECT cents,snapshot,route_hash,expires_at>clock_timestamp() FROM pd_integrated_quotes WHERE id=%s AND owner=%s',(qid,uid)).fetchone()
            if not q or q[2]!=rh:raise Rejected('route_quote_mismatch',409)
            if not q[3]:raise Rejected('route_quote_expired',409)
            oid=uuid4()
            n=c.execute('INSERT INTO pd_integrated_orders(id,owner,request_key,body_hash,payload,cents,quote_id,quote_snapshot) VALUES(%s,%s,%s,%s,%s::jsonb,%s,%s,%s::jsonb) RETURNING ui_id',
                (oid,uid,p['request_key'],digest,json.dumps(p,ensure_ascii=False),q[0],qid,json.dumps(q[1]))).fetchone()[0]
            audit(c,oid,'passenger','created',{'genuine_telegram':True})
        return jsonify(ok=True,order_id=n,dispatch_order_id=str(oid),replayed=False,price=f'{q[0]/100:.2f}')
    @app.get('/api/orders')
    def history():
        uid=identify()
        with db() as c:rows=c.execute('SELECT ui_id,id,owner,payload,status,pilot,confirmed,paid,cents FROM pd_integrated_orders WHERE owner=%s ORDER BY ui_id DESC LIMIT 30',(uid,)).fetchall()
        return jsonify(orders=[row_json(r) for r in rows])
    @app.get('/api/pilot-card')
    @app.get('/api/pilot-card/photo')
    def pilot_card():
        identify();raw=request.args.get('order_id')
        if raw is not None and (not raw.isdecimal() or not 0<int(raw)<2**53):raise Rejected('invalid_order_id',400)
        with db() as c:
            try:r=owned(c,n=int(raw) if raw else None)
            except Rejected:
                if raw:raise
                return jsonify(cards=[])
        if request.path.endswith('/photo'):return '',404
        cards=[{'order_id':r[0],'pilot':{'name':'QA Pilot One','vehicle':'QA Synthetic Sedan','vehicle_year':2020,'plate':'QA 001'}}] if r[5] else []
        if raw:
            if not cards:raise Rejected('driver_not_assigned',404)
            return jsonify(cards[0])
        return jsonify(cards=cards)
    @app.post('/qa/orders/<int:n>/confirm')
    def confirm(n):
        if request.get_json(silent=True)!={}:raise Rejected('empty_body_required',400)
        with db() as c:
            r=owned(c,n=n,lock=True)
            if r[4]!='assigned' or not r[5]:raise Rejected('assignment_required')
            c.execute('UPDATE pd_integrated_orders SET confirmed=true,updated_at=clock_timestamp() WHERE id=%s',(r[1],))
            audit(c,r[1],'passenger','confirmed')
        return jsonify(confirmed=True,order_id=n)
    @app.post('/qa/checkout/<uuid:oid>/stripe')
    def checkout(oid):
        if request.get_json(silent=True)!={}:raise Rejected('empty_body_required',400)
        with db() as c:
            r=owned(c,oid=oid,lock=True)
            if r[4]!='assigned' or not r[5] or not r[6] or r[7]:raise Rejected('assigned_confirmed_unpaid_required')
            cents=r[8]
            state='trip_'+base64.urlsafe_b64encode(hmac.new(marker.encode(),f'return:{oid}:{r[2]}'.encode(),hashlib.sha256).digest()[:24]).decode()
            c.execute("INSERT INTO pd_integrated_returns(token_hash,order_id,owner,expires_at) VALUES(%s,%s,%s,clock_timestamp()+interval '24 hours') ON CONFLICT(order_id) DO NOTHING",
                (hashlib.sha256(state.encode()).hexdigest(),oid,r[2]))
            idem=f'pd-integrated-qa:v2:{oid}:{cents}:eur'
            c.execute("INSERT INTO pd_integrated_attempts(order_id,idempotency_key,amount_cents,currency) VALUES(%s,%s,%s,'eur') ON CONFLICT DO NOTHING",(oid,idem,cents))
            saved=c.execute('SELECT session_id,checkout_url,idempotency_key FROM pd_integrated_attempts WHERE order_id=%s',(oid,)).fetchone()
            idem=saved[2]
            if saved[0] and saved[1]:
                audit(c,oid,'passenger','checkout_retry')
                return jsonify(order_id=str(oid),checkout_url=saved[1],session_id=saved[0],sandbox_only=True,replayed=True,return_start_param=state)
        try:s=provider.create(oid,origin,idem,cents=cents,return_state=state)
        except Exception:raise Rejected('sandbox_checkout_unavailable',503)
        u=urlsplit(s.get('url') or '')
        if (s.get('livemode') is not False or s.get('mode')!='payment' or not SID.fullmatch(s.get('id','')) or
            s.get('amount_total')!=cents or s.get('currency')!='eur' or s.get('client_reference_id')!=str(oid) or
            s.get('metadata',{}).get('pd_flow')!=FLOW or s.get('metadata',{}).get('pd_order_id')!=str(oid) or
            u.scheme!='https' or u.netloc!='checkout.stripe.com' or u.path not in ('/c/pay/'+s['id'],'/g/pay/'+s['id'])):
            raise Rejected('unexpected_sandbox_response',502)
        with db() as c:
            r=owned(c,oid=oid,lock=True)
            if r[7]:raise Rejected('already_paid')
            bound=c.execute('UPDATE pd_integrated_attempts SET session_id=%s,checkout_url=%s WHERE order_id=%s AND (session_id IS NULL OR session_id=%s) RETURNING order_id',
                (s['id'],s['url'],oid,s['id'])).fetchone()
            if not bound:raise Rejected('session_conflict')
            audit(c,oid,'passenger','checkout_created',{'session_id':s['id']})
        return jsonify(order_id=str(oid),checkout_url=s['url'],session_id=s['id'],sandbox_only=True,replayed=False,return_start_param=state)
    @app.post('/payment-qa/stripe-events')
    def webhook():
        raw=request.get_data(cache=False)
        checked=checked_event(raw,request.headers.get('Stripe-Signature',''),webhook_secret)
        if checked is None:return jsonify(ignored=True)
        event,oid,obj=checked
        with db() as c:
            r=c.execute('SELECT confirmed,paid,status,pilot,cents FROM pd_integrated_orders WHERE id=%s FOR UPDATE',(oid,)).fetchone()
            a=c.execute('SELECT session_id,intent_id,amount_cents,currency FROM pd_integrated_attempts WHERE order_id=%s',(oid,)).fetchone()
            if not r or not a or a[0]!=obj['id'] or not r[0] or not r[3] or (a[1] and a[1]!=obj['payment_intent']) or r[4]!=obj['amount_total'] or a[2:]!=(r[4],'eur'):raise Rejected('unmatched_order_payment')
            digest=hashlib.sha256(raw).hexdigest()
            previous=c.execute('SELECT order_id,session_id,body_hash FROM pd_integrated_events WHERE event_id=%s',(event['id'],)).fetchone()
            if previous and previous[:2]!=(oid,obj['id']):raise Rejected('event_conflict')
            if not previous:
                c.execute('INSERT INTO pd_integrated_events(event_id,order_id,session_id,body_hash,kind) VALUES(%s,%s,%s,%s,%s)',(event['id'],oid,obj['id'],digest,event['type']))
                c.execute('UPDATE pd_integrated_attempts SET intent_id=%s WHERE order_id=%s',(obj['payment_intent'],oid))
                if not r[1]:
                    c.execute('UPDATE pd_integrated_orders SET paid=true,updated_at=clock_timestamp() WHERE id=%s',(oid,))
                    audit(c,oid,'stripe_signed_webhook','paid',{'event_id':event['id'],'session_id':obj['id'],'intent_id':obj['payment_intent']})
            c.execute('INSERT INTO pd_integrated_receipts(event_id,replay) VALUES(%s,%s)',(event['id'],bool(previous)))
        print('INTEGRATED_QA_WEBHOOK order='+str(oid)+' event='+event['id']+' replay='+str(bool(previous)).lower(),flush=True)
        return jsonify(order_id=str(oid),paid=True,replay=bool(previous))
    @app.get('/dispatch')
    @app.get('/dispatch/map')
    def dispatch():
        role('dispatcher')
        text=render_template_string((MEDIA/'pd_dispatcher_mapbox.html').read_text(encoding='utf-8'),
            csrf=csrf(),mapbox_token='',test_sync_enabled=False,persistent_queue_enabled=True,pilot_availability_enabled=True,
            gps_sync_enabled=False,order_gps_enabled=False,test_queue_link=None,telegram_test_enabled=False,
            analytics_enabled=False,pilot_intake_enabled=False,pilot_add_url=None,app_controls_enabled=False,staging_registry=False)
        return Response(text.replace('</body>','<script src="/integrated/bridge.js"></script></body>'),mimetype='text/html')
    @app.get('/dispatch/orders/state')
    def dispatch_state():
        role('dispatcher')
        with db() as c:rows=c.execute('SELECT ui_id,id,owner,payload,status,pilot,confirmed,paid,cents FROM pd_integrated_orders ORDER BY ui_id DESC LIMIT 100').fetchall()
        orders=[]
        for r in rows:
            p=r[3];orders.append(dict(id=str(r[1]),source='telegram_miniapp',source_order_id=str(r[0]),origin=p['origin'],destination=p['destination'],
                trip_date=p['trip_date'],trip_time=p['trip_time'],status=r[4],created_at='',website_contact=None,
                quoted_total_cents=r[8],payment_method='card',paid=r[7],confirmed=r[6],pilot=r[5]))
        return jsonify(orders=orders,persistent=True)
    @app.get('/dispatch/orders/eligible-pilots')
    def eligible():
        role('dispatcher')
        with db() as c:busy=c.execute("SELECT EXISTS(SELECT 1 FROM pd_integrated_orders WHERE pilot=%s AND status<>'finished')",(PILOT,)).fetchone()[0]
        return jsonify(pilots=[] if busy else [{'id':PILOT}])
    @app.post('/dispatch/orders/<uuid:oid>/assign')
    def assign(oid):
        role('dispatcher');form_guard()
        if set(request.form)!={'csrf','pilot_id'} or request.form['pilot_id']!=PILOT:raise Rejected('invalid_test_pilot',400)
        with db() as c:
            c.execute('SELECT pg_advisory_xact_lock(612120017)')
            r=c.execute('SELECT status,pilot FROM pd_integrated_orders WHERE id=%s FOR UPDATE',(oid,)).fetchone()
            if not r:raise Rejected('order_not_found',404)
            if r==('assigned',PILOT):return jsonify(order_id=str(oid),status='assigned',changed=False)
            if r[0]!='requested':raise Rejected('assignment_conflict')
            if c.execute("SELECT 1 FROM pd_integrated_orders WHERE pilot=%s AND status<>'finished'",(PILOT,)).fetchone():raise Rejected('pilot_busy')
            c.execute("UPDATE pd_integrated_orders SET status='assigned',pilot=%s,updated_at=clock_timestamp() WHERE id=%s",(PILOT,oid))
            audit(c,oid,'dispatcher','assigned',{'pilot':PILOT,'automatic':False})
        return jsonify(order_id=str(oid),status='assigned',changed=True)
    @app.get('/qa-driver')
    def driver():
        role('driver')
        return Response('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PRIVATE DRIVE · QA Driver</title><link rel="stylesheet" href="/assets/pd-black-gold.css"><main style="padding:20px;max-width:680px;margin:auto"><h1>Тестовый водитель</h1><p>QA Pilot One · QA 001</p><div id="qaDriverOrders"></div></main><script src="/integrated/bridge.js"></script>',mimetype='text/html')
    @app.get('/qa-driver/orders')
    def driver_orders():
        role('driver')
        with db() as c:rows=c.execute('SELECT id,status,confirmed,paid FROM pd_integrated_orders WHERE pilot=%s ORDER BY ui_id DESC LIMIT 30',(PILOT,)).fetchall()
        return jsonify(orders=[dict(id=str(r[0]),status=r[1],confirmed=r[2],paid=r[3]) for r in rows],csrf=csrf())
    @app.post('/qa-driver/orders/<uuid:oid>')
    def driver_action(oid):
        role('driver')
        if not hmac.compare_digest(session.get('csrf','_'),request.headers.get('X-QA-CSRF','')):raise Rejected('csrf_required',403)
        d=request.get_json(silent=True)
        if not isinstance(d,dict) or set(d)!={'action'}:raise Rejected('invalid_driver_action',400)
        states={'approach':('assigned','approaching'),'arrive':('approaching','arrived'),'start':('arrived','underway'),'finish':('underway','finished')}
        if d['action'] not in states:raise Rejected('invalid_driver_action',400)
        before,after=states[d['action']]
        with db() as c:
            r=c.execute('SELECT status,confirmed,paid FROM pd_integrated_orders WHERE id=%s AND pilot=%s FOR UPDATE',(oid,PILOT)).fetchone()
            if not r:raise Rejected('assigned_order_required',404)
            if r[0]==after:return jsonify(order_id=str(oid),status=after,replayed=True)
            if r!=(before,True,True):raise Rejected('confirmed_stripe_payment_required')
            c.execute('UPDATE pd_integrated_orders SET status=%s,updated_at=clock_timestamp() WHERE id=%s',(after,oid))
            audit(c,oid,'test_driver',after)
        return jsonify(order_id=str(oid),status=after,replayed=False)
    @app.get('/integrated/evidence')
    def evidence():
        role('dispatcher')
        with db() as c:
            r=owned(c)
            attempts=c.execute('SELECT session_id,intent_id FROM pd_integrated_attempts WHERE order_id=%s',(r[1],)).fetchall()
            events=c.execute('SELECT event_id,kind FROM pd_integrated_events WHERE order_id=%s',(r[1],)).fetchall()
            receipts=c.execute('SELECT replay FROM pd_integrated_receipts WHERE event_id IN (SELECT event_id FROM pd_integrated_events WHERE order_id=%s)',(r[1],)).fetchall()
            audits=c.execute('SELECT actor,action,details,happened_at::text FROM pd_integrated_audit WHERE order_id=%s ORDER BY seq',(r[1],)).fetchall()
            count=c.execute('SELECT count(*) FROM pd_integrated_orders').fetchone()[0]
        return jsonify(order=row_json(r),order_count=count,attempts=attempts,events=events,receipts=receipts,audit=audits,
            database_isolated=True,sandbox_only=True,real_charge_cents=0,sms=0,notifications=0)
    @app.get('/integrated/context')
    def context():identify();return jsonify(csrf=csrf())
    @app.get('/integrated/preflight')
    def preflight():
        role('dispatcher')
        with db() as c:
            count=c.execute('SELECT count(*) FROM pd_integrated_orders').fetchone()[0]
            binding=c.execute('SELECT account_id,endpoint_id FROM pd_integrated_webhook_config WHERE singleton').fetchone()
        return jsonify(order_count=count,webhook_account=binding[0],webhook_endpoint=binding[1],database_isolated=True,
            manual_assignment=True,sandbox_only=True,sms=False,notifications=False)
    @app.post('/dispatch/logout')
    def logout():form_guard();session.clear();return redirect('/payment-qa/',303)
    @app.route('/api/<path:other>',methods=['GET','POST','PATCH','DELETE'])
    def unsupported(other):identify();raise Rejected('unsupported_in_integrated_qa',403)
    return app
