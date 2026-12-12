"""Focused local contracts. No real Telegram login, Stripe calls, or old order replay."""
import hashlib,hmac,json,logging,sys,time,unittest
from contextlib import contextmanager
from unittest.mock import patch
from uuid import uuid4
from urllib.parse import parse_qs,urlsplit
import psycopg
from pathlib import Path
from integrated_app import create_integrated,IntegratedStripe,FLOW
from route_pricing import ExistingRoutePricing
from pd_transfer_launch_qa import LaunchDenied

HOST='private-drive-mini-payment-qa-21im.onrender.com';BASE='https://'+HOST
DSN='host=127.0.0.1 port=55449 dbname=pd_mini_payment_qa_20261211 user=postgres'
SECRET='whsec_local_return_price_fixture'
CITY=dict(ride_service='taxi',origin='Vilnius station',destination='Vilnius Antakalnis',
    origin_coordinates=[25.28,54.68],destination_coordinates=[25.31,54.71],roundtrip=False,extras=[],stop_address='')
TRANSFER=dict(ride_service='transfer',origin='Vilnius airport VNO',destination='Trakai',
    origin_coordinates=[25.285,54.634],destination_coordinates=[24.934,54.638],roundtrip=False,extras=[],stop_address='')

class Road:
    broken=False
    def geocode(self,label):
        if self.broken:raise OSError('fixture routing outage')
        lat,lon=map(float,label.split(','));return [lon,lat]
    def locality(self, point):
        return ''  # This fixture covers non-fixed fares.
    def ors_request(self,url,body):
        if self.broken:raise OSError('fixture routing outage')
        points=json.loads(body)['coordinates'];transfer=points[-1][1]<54.65
        return {'features':[{'properties':{'summary':{'distance':42100 if transfer else 6400,'duration':2280 if transfer else 900}},'geometry':{'coordinates':points}}]}

class Provider:
    def __init__(self):self.calls=[];self.wrong_amount=False
    def create(self,oid,origin,idem,*,cents,return_state):
        self.calls.append(dict(oid=str(oid),cents=cents,idem=idem,state=return_state))
        sid='cs_test_local_'+oid.hex
        return dict(id=sid,url='https://checkout.stripe.com/c/pay/'+sid,livemode=False,mode='payment',
            amount_total=cents+(1 if self.wrong_amount else 0),currency='eur',client_reference_id=str(oid),metadata={'pd_flow':FLOW,'pd_order_id':str(oid)})

class Contracts(unittest.TestCase):
    def setUp(self):
        with psycopg.connect(DSN) as c:
            self.assertEqual(c.execute('SHOW data_directory').fetchone()[0],'/tmp/pd-return-pricing-20261212/data')
            self.assertEqual(c.execute('SELECT current_database(),inet_server_port()').fetchone(),('pd_mini_payment_qa_20261211',55449))
            c.execute('TRUNCATE pd_integrated_orders,pd_integrated_quotes RESTART IDENTITY CASCADE')
        self.road=Road();self.road.broken=False;self.pricing=ExistingRoutePricing(road=self.road);self.provider=Provider()
        @contextmanager
        def db():
            with psycopg.connect(DSN) as c:yield c
        def verify(raw,bot,tester):
            values=parse_qs(raw)
            if values.get('fixture')!=['valid'] or abs(time.time()-int(values.get('auth_date',['0'])[0]))>900:raise LaunchDenied('invalid')
            return 101
        self.app=create_integrated(HOST,101,db,'sk_test_only_local','m'*48,SECRET,provider=self.provider,verify=verify,pricing=self.pricing)
        self.app.testing=True;self.client=self.app.test_client()
        self.proof='fixture=valid&auth_date='+str(int(time.time()))
        self.headers={'Origin':BASE,'X-Forwarded-Proto':'https','X-Telegram-Init-Data':self.proof}
    def call(self,path,body=None,*,headers=None,client=None):
        return (client or self.client).open(path,base_url=BASE,method='GET' if body is None else 'POST',json=body,headers=self.headers if headers is None else headers)
    def order(self,route=CITY):
        quote=self.call('/api/route',route);self.assertEqual(quote.status_code,200,quote.json)
        payload=dict(route,quote_id=quote.json['quote_id'],request_key=uuid4().hex,trip_date='14.12.2026',trip_time='12:00',payment_method='Банковский перевод',passengers=1,luggage='Не указано')
        created=self.call('/api/order',payload);self.assertEqual(created.status_code,200,created.json)
        return created.json,payload,quote.json
    def checkout(self,route=TRANSFER):
        order,payload,quote=self.order(route)
        with psycopg.connect(DSN) as c:c.execute("UPDATE pd_integrated_orders SET status='assigned',pilot='qa-integrated-pilot',confirmed=true WHERE id=%s",(order['dispatch_order_id'],))
        response=self.call('/qa/checkout/'+order['dispatch_order_id']+'/stripe',{})
        return order,payload,quote,response
    def event(self,order,checkout,cents,*,eid='evt_localreturnprice',kind='checkout.session.completed',currency='eur'):
        doc={'id':eid,'object':'event','type':kind,'livemode':False,'data':{'object':dict(id=checkout['session_id'],object='checkout.session',
            mode='payment',payment_status='paid',livemode=False,amount_total=cents,currency=currency,client_reference_id=order['dispatch_order_id'],
            payment_intent='pi_localreturnprice',metadata={'pd_flow':FLOW,'pd_order_id':order['dispatch_order_id']})}}
        raw=json.dumps(doc).encode();stamp=int(time.time());signature=hmac.new(SECRET.encode(),str(stamp).encode()+b'.'+raw,hashlib.sha256).hexdigest()
        return self.client.post('/payment-qa/stripe-events',base_url=BASE,data=raw,headers={'X-Forwarded-Proto':'https','Stripe-Signature':f't={stamp},v1={signature}'})
    def test_existing_city_and_transfer_calculator(self):
        city=self.call('/api/route',CITY);transfer=self.call('/api/route',TRANSFER)
        self.assertEqual(city.json['price'],'13.76');self.assertEqual(transfer.json['price'],'45.89')
        self.assertEqual((city.json['cents'],transfer.json['cents']),(1376,4589))
        self.assertNotEqual(city.json['quote_id'],transfer.json['quote_id'])
        self.assertNotIn('Euro_Baltic_Transfer',sys.modules)
        self.assertEqual(city.json['quote_source'],'existing_server_calculator')
    def test_control_airport_order_keeps_40_through_checkout_webhook_and_return(self):
        from route_pricing import VNO_TERMINAL
        terminal=[25.2805,54.6430]
        self.road.locality=lambda point:'Naujininkai' if point==terminal else 'Vilnius'
        default_geocode=self.road.geocode
        self.road.geocode=lambda label:terminal if label==VNO_TERMINAL else default_geocode(label)
        route=dict(CITY,ride_service='transfer',destination='Airport pin',destination_coordinates=terminal)
        order,payload,quote,checkout=self.checkout(route)
        self.assertEqual(checkout.status_code,200)
        self.assertEqual((quote['price'],order['price'],self.provider.calls[0]['cents']),('40.00','40.00',4000))
        replay=self.call('/api/order',payload).json
        self.assertEqual(replay['dispatch_order_id'],order['dispatch_order_id'])
        self.assertEqual(self.event(order,checkout.json,2500).status_code,409)
        self.assertEqual(self.event(order,checkout.json,4000).status_code,200)
        locator=checkout.json['return_start_param']
        proof=self.headers|{'X-Telegram-Init-Data':self.proof+'&start_param='+locator}
        resumed=self.call('/integrated/resume',{'start_param':locator},headers=proof)
        self.assertEqual(resumed.json['order']['dispatch_order_id'],order['dispatch_order_id'])
        self.assertTrue(resumed.json['order']['paid'])

    def test_unavailable_routing_has_no_fixed_fallback(self):
        self.road.broken=True
        with self.assertLogs('qa-route',level='ERROR'):
            unavailable=self.call('/api/route',TRANSFER)
        self.assertEqual(unavailable.status_code,503);self.assertFalse(unavailable.json['available'])
        # Even the old special Vilnius/Kaunas fallback is disallowed on outage.
        with self.assertLogs('qa-route',level='ERROR'):
            special=self.call('/api/route',dict(CITY,origin='Vilnius',destination='Kaunas'))
        self.assertEqual(special.status_code,503)
        self.assertNotIn('price',special.json)
        with psycopg.connect(DSN) as c:self.assertEqual(c.execute('SELECT count(*) FROM pd_integrated_orders').fetchone()[0],0)
        self.assertFalse(self.provider.calls)
    def test_order_requires_current_owned_route_quote_and_rejects_price(self):
        quote=self.call('/api/route',CITY).json
        payload=dict(CITY,request_key=uuid4().hex,trip_date='14.12.2026',trip_time='12:00')
        self.assertEqual(self.call('/api/order',payload).status_code,409)
        self.assertEqual(self.call('/api/order',dict(payload,quote_id=quote['quote_id'],price=1)).status_code,400)
        self.assertEqual(self.call('/api/order',dict(payload,quote_id=quote['quote_id'],destination='Changed address')).status_code,409)
        with psycopg.connect(DSN) as c:c.execute('UPDATE pd_integrated_quotes SET owner=202 WHERE id=%s',(quote['quote_id'],))
        self.assertEqual(self.call('/api/order',dict(payload,quote_id=quote['quote_id'])).status_code,409)
        with psycopg.connect(DSN) as c:c.execute('UPDATE pd_integrated_quotes SET owner=101 WHERE id=%s',(quote['quote_id'],))
        with psycopg.connect(DSN) as c:c.execute("UPDATE pd_integrated_quotes SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s",(quote['quote_id'],))
        self.assertEqual(self.call('/api/order',dict(payload,quote_id=quote['quote_id'])).json['error_code'],'route_quote_expired')
    def test_saved_price_checkout_retry_and_wrong_provider_amount(self):
        order,payload,quote,response=self.checkout();self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(order['price'],'45.89');self.assertEqual(self.provider.calls[0]['cents'],4589)
        self.assertIn(':4589:eur',self.provider.calls[0]['idem'])
        self.road.broken=True
        self.assertEqual(self.call('/api/order',payload).json['dispatch_order_id'],order['dispatch_order_id'])
        retry=self.call('/qa/checkout/'+order['dispatch_order_id']+'/stripe',{})
        self.assertEqual(retry.json['session_id'],response.json['session_id']);self.assertTrue(retry.json['replayed']);self.assertEqual(len(self.provider.calls),1)
        with psycopg.connect(DSN) as c:
            row=c.execute('SELECT cents,quote_snapshot FROM pd_integrated_orders').fetchone()
        self.assertEqual(row[0],4589);self.assertEqual(row[1]['price'],'45.89')
    def test_booking_and_webhook_work_with_actual_restricted_runtime_grants(self):
        # Match hosted permissions, rather than exercising all SQL as postgres.
        with psycopg.connect(DSN) as c:
            self.assertFalse(c.execute("SELECT has_table_privilege('pd_mini_payment_qa_runtime','pd_integrated_quotes','UPDATE')").fetchone()[0])
        @contextmanager
        def restricted():
            with psycopg.connect(DSN) as c:
                c.execute('SET LOCAL ROLE pd_mini_payment_qa_runtime')
                yield c
        self.app=create_integrated(HOST,101,restricted,'sk_test_only_local','m'*48,SECRET,
            provider=self.provider,verify=lambda raw,bot,tester:101,pricing=self.pricing)
        self.app.testing=True;self.client=self.app.test_client()
        order,payload,quote,response=self.checkout()
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(self.call('/api/order',payload).json['dispatch_order_id'],order['dispatch_order_id'])
        self.assertEqual(self.event(order,response.json,4589).status_code,200)
        self.assertTrue(self.call('/api/orders').json['orders'][0]['paid'])
        with psycopg.connect(DSN) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM pd_integrated_orders').fetchone()[0],1)
    def test_provider_wrong_price_rejected(self):
        self.provider.wrong_amount=True
        order,payload,quote,response=self.checkout()
        self.assertEqual(response.status_code,502)
        with psycopg.connect(DSN) as c:self.assertIsNone(c.execute('SELECT session_id FROM pd_integrated_attempts').fetchone()[0])
    def test_only_signed_webhook_matching_saved_amount_can_pay(self):
        order,payload,quote,response=self.checkout();checkout=response.json
        self.assertEqual(self.event(order,checkout,4590).status_code,409)
        self.assertEqual(self.event(order,checkout,4589,currency='usd').status_code,409)
        invalid=self.client.post('/payment-qa/stripe-events',base_url=BASE,data=b'{}',headers={'X-Forwarded-Proto':'https','Stripe-Signature':'wrong'})
        self.assertEqual(invalid.status_code,400)
        self.assertFalse(self.call('/api/orders').json['orders'][0]['paid'])
        self.assertEqual(self.event(order,checkout,4589).status_code,200)
        self.assertTrue(self.event(order,checkout,4589).json['replay'])
        self.assertEqual(self.event(order,checkout,4589,eid='evt_localasync',kind='checkout.session.async_payment_succeeded').status_code,200)
        with psycopg.connect(DSN) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM pd_integrated_audit WHERE action='paid'").fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM pd_integrated_attempts').fetchone()[0],1)
        self.assertTrue(self.call('/api/orders').json['orders'][0]['paid'])
    def test_return_is_generic_and_resumes_same_owned_order_only(self):
        order,payload,quote,response=self.checkout();state=response.json['return_start_param']
        self.assertLessEqual(len(state),64)
        outside=self.app.test_client()
        page=self.call('/payment-qa/return?state='+state+'&paid=true',headers={'X-Forwarded-Proto':'https'},client=outside)
        self.assertEqual(page.status_code,200);self.assertIn('Вернуться к поездке',page.text)
        self.assertIn('https://t.me/Privatdraivbot/paymentqa?startapp='+state,page.text)
        self.assertNotIn(order['dispatch_order_id'],page.text);self.assertNotIn('QA Passenger',page.text)
        self.assertFalse(self.call('/api/orders').json['orders'][0]['paid'])
        headers=self.headers|{'X-Telegram-Init-Data':self.proof+'&start_param='+state}
        resumed=self.call('/integrated/resume',{'start_param':state},headers=headers)
        self.assertEqual(resumed.json['order']['dispatch_order_id'],order['dispatch_order_id']);self.assertFalse(resumed.json['order']['paid'])
        self.assertEqual(self.call('/integrated/resume',{'start_param':state},headers={'Origin':BASE,'X-Forwarded-Proto':'https'},client=outside).status_code,401)
        self.assertEqual(self.call('/integrated/resume',{'start_param':state}).status_code,400)
        self.assertEqual(self.call('/integrated/resume',{'start_param':state},headers=headers|{'X-Telegram-Init-Data':'fixture=valid&auth_date=1&start_param='+state}).status_code,401)
        for malformed in ([],['x'],{'start_param':1},{'start_param':state,'paid':True}):
            self.assertEqual(self.call('/integrated/resume',malformed,headers=headers).status_code,400)
        with psycopg.connect(DSN) as c:c.execute('UPDATE pd_integrated_returns SET owner=202')
        self.assertEqual(self.call('/integrated/resume',{'start_param':state},headers=headers).status_code,404)
        self.assertEqual(self.call('/qa/orders/by-uuid/'+str(uuid4())).status_code,404)
        with psycopg.connect(DSN) as c:c.execute('UPDATE pd_integrated_orders SET owner=202 WHERE id=%s',(order['dispatch_order_id'],))
        self.assertEqual(self.call('/qa/orders/by-uuid/'+order['dispatch_order_id']).status_code,404)
    def test_expired_and_forged_locator_do_not_authorize_or_pay(self):
        order,payload,quote,response=self.checkout();state=response.json['return_start_param'];headers=self.headers|{'X-Telegram-Init-Data':self.proof+'&start_param='+state}
        with psycopg.connect(DSN) as c:c.execute("UPDATE pd_integrated_returns SET expires_at=clock_timestamp()-interval '1 second'")
        self.assertEqual(self.call('/integrated/resume',{'start_param':state},headers=headers).status_code,410)
        other='trip_'+'x'*32
        self.assertEqual(self.call('/integrated/resume',{'start_param':other},headers=self.headers|{'X-Telegram-Init-Data':self.proof+'&start_param='+other}).status_code,404)
        self.assertFalse(self.call('/api/orders').json['orders'][0]['paid'])
    def test_sdk_uses_stored_cents_and_same_return_locator(self):
        class Result:
            def to_dict(self):return {}
        captures=[]
        obj=object.__new__(IntegratedStripe)
        from types import SimpleNamespace
        obj.client=SimpleNamespace(v1=SimpleNamespace(checkout=SimpleNamespace(sessions=SimpleNamespace(create=lambda params,options:(captures.append((params,options)) or Result())))))
        obj.create(uuid4(),BASE,'local-key',cents=4589,return_state='trip_'+'x'*32)
        params,options=captures[0]
        self.assertEqual(params['line_items'][0]['price_data']['unit_amount'],4589)
        self.assertEqual(params['success_url'],BASE+'/payment-qa/return?state=trip_'+'x'*32)
        self.assertEqual(options['idempotency_key'],'local-key')

    def test_repeatable_migration_preserves_legacy_order_and_attempt(self):
        oid=uuid4()
        with psycopg.connect(DSN) as c:
            # Emulate an existing 115bde0 order/attempt, in this owned cluster only.
            c.execute('INSERT INTO pd_integrated_orders(id,owner,request_key,body_hash,payload,cents) VALUES(%s,101,%s,%s,%s::jsonb,11000)',
                (oid,uuid4().hex,'a'*64,json.dumps({'origin':'old QA','destination':'old QA destination'})))
            c.execute('INSERT INTO pd_integrated_attempts(order_id,idempotency_key,session_id,checkout_url) VALUES(%s,%s,%s,%s)',
                (oid,'old-local-attempt','cs_test_legacyfixture','https://checkout.stripe.com/c/pay/cs_test_legacyfixture'))
            sql=Path(__file__).with_name('integrated_pricing_schema.sql').read_text(encoding='utf-8')
            c.execute(sql);c.execute(sql)
            self.assertEqual(c.execute('SELECT cents,quote_id,quote_snapshot FROM pd_integrated_orders WHERE id=%s',(oid,)).fetchone(),(11000,None,None))
            self.assertEqual(c.execute('SELECT session_id,amount_cents,currency FROM pd_integrated_attempts WHERE order_id=%s',(oid,)).fetchone(),('cs_test_legacyfixture',11000,'eur'))
            self.assertIsNone(c.execute("SELECT column_default FROM information_schema.columns WHERE table_name='pd_integrated_orders' AND column_name='cents'").fetchone()[0])

if __name__=='__main__':unittest.main(verbosity=2)
