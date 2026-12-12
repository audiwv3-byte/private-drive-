"""Safety/transaction contracts for the new adapter; not Telegram or Stripe acceptance."""
import hashlib,hmac,json,os,time,unittest
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID
from types import SimpleNamespace
import psycopg
from integrated_app import create_integrated,FLOW

CENTS=11000 # Historical local contract fixture only; not a runtime fare.

HOST='private-drive-mini-payment-qa-21im.onrender.com'
BASE='https://'+HOST
SECRET='whsec_local_unit_signature_only'
DSN='host=127.0.0.1 port=55446 dbname=pd_mini_payment_qa_20261211 user=postgres'

class Provider:
    def __init__(self):self.calls=[]
    def create(self,oid,origin,idem,*,cents,return_state):
        self.calls.append(idem);sid='cs_test_fixture_'+oid.hex
        return dict(id=sid,url='https://checkout.stripe.com/c/pay/'+sid,livemode=False,mode='payment',
            amount_total=cents,currency='eur',client_reference_id=str(oid),metadata={'pd_order_id':str(oid),'pd_flow':FLOW})

class Pricing:
    def calculate(self,data):return dict(available=True,price='110.00',cents=CENTS,currency='eur',quote_source='old_contract_fixture')

class IntegrationContract(unittest.TestCase):
    def setUp(self):
        with psycopg.connect(DSN) as c:
            self.assertEqual(c.execute('SHOW data_directory').fetchone()[0],'/tmp/pd-mini-integrated-20261212/data')
            self.assertEqual(c.execute('SELECT current_database(),inet_server_port()').fetchone(),('pd_mini_payment_qa_20261211',55446))
            c.execute('TRUNCATE pd_integrated_orders RESTART IDENTITY CASCADE')
    def test_transactional_boundaries(self):
        @contextmanager
        def db():
            with psycopg.connect(DSN) as c:yield c
        provider=Provider()
        def verify(raw,bot,tester):return 101 if raw.startswith('auth_date=') else 102
        app=create_integrated(HOST,101,db,'sk_test_local_fixture_only','m'*48,SECRET,provider=provider,verify=verify,pricing=Pricing())
        app.testing=True;c=app.test_client()
        hdr={'Origin':BASE,'X-Forwarded-Proto':'https','X-Telegram-Init-Data':'auth_date='+str(int(time.time()))}
        def send(path,body=None,client=c,headers=hdr):
            return client.open(path,base_url=BASE,method='GET' if body is None else 'POST',json=body,headers=headers)
        payload=dict(request_key='integration_unit_request_0001',ride_service='transfer',origin='Вильнюс',destination='Каунас',trip_date='14.12.2026',trip_time='12:00',payment_method='Банковский перевод',passengers=1,luggage='1')
        self.assertEqual(send('/api/orders',headers=hdr|{'X-Telegram-Init-Data':'wrong'}).status_code,401)
        payload['quote_id']=send('/api/route',payload).json['quote_id']
        created=send('/api/order',payload);self.assertEqual(created.status_code,200)
        oid=created.json['dispatch_order_id'];n=created.json['order_id']
        self.assertEqual(send('/api/order',payload).json['dispatch_order_id'],oid)
        def repeat(_):return send('/api/order',payload,client=app.test_client()).json['dispatch_order_id']
        with ThreadPoolExecutor(max_workers=4) as pool:self.assertEqual(set(pool.map(repeat,range(8))),{oid})
        self.assertEqual(send('/api/order',payload|{'luggage':'2'}).status_code,409)
        self.assertEqual(send('/api/order',payload|{'request_key':'different_request_00002'}).status_code,409)
        self.assertEqual(send('/qa/checkout/'+oid+'/stripe',{}).status_code,409)
        self.assertEqual(send('/qa/orders/'+str(n)+'/confirm',{}).status_code,409)
        self.assertEqual(send('/api/pilot-card?order_id='+str(n)).status_code,404)
        boot=send('/integrated/session',{'role':'dispatcher'});self.assertEqual(boot.status_code,200);csrf=boot.json['csrf']
        page=send('/dispatch');self.assertEqual(page.status_code,200)
        self.assertIn('Диспетчерская',page.get_data(as_text=True))
        self.assertEqual(send('/dispatch/orders/state').json['orders'][0]['id'],oid)
        bad=c.post('/dispatch/orders/'+oid+'/assign',base_url=BASE,data={'csrf':'wrong','pilot_id':'qa-integrated-pilot'},headers=hdr)
        self.assertEqual(bad.status_code,403)
        def assign():return c.post('/dispatch/orders/'+oid+'/assign',base_url=BASE,data={'csrf':csrf,'pilot_id':'qa-integrated-pilot'},headers=hdr)
        self.assertTrue(assign().json['changed']);self.assertFalse(assign().json['changed'])
        card=send('/api/pilot-card?order_id='+str(n)).json['pilot'];self.assertNotIn('phone',card)
        self.assertEqual(send('/api/pilot-card?order_id=999999').status_code,404)
        self.assertEqual(send('/qa/checkout/'+oid+'/stripe',{}).status_code,409)
        self.assertEqual(send('/qa/orders/'+str(n)+'/confirm',{}).status_code,200)
        send('/integrated/session',{'role':'driver'})
        self.assertEqual(send('/qa-driver/orders/'+oid,{'action':'approach'},headers=hdr|{'X-QA-CSRF':csrf}).status_code,409)
        checkout=send('/qa/checkout/'+oid+'/stripe',{});self.assertEqual(checkout.status_code,200)
        retry=send('/qa/checkout/'+oid+'/stripe',{});self.assertTrue(retry.json['replayed']);self.assertEqual(retry.json['session_id'],checkout.json['session_id'])
        self.assertEqual(len(provider.calls),1)
        event={'id':'evt_integrationfixture1','object':'event','type':'checkout.session.completed','livemode':False,
            'data':{'object':dict(id=checkout.json['session_id'],object='checkout.session',mode='payment',payment_status='paid',livemode=False,
                currency='eur',amount_total=CENTS,client_reference_id=oid,payment_intent='pi_integrationfixture1',metadata={'pd_order_id':oid,'pd_flow':FLOW})}}
        def webhook(value,valid=True):
            raw=json.dumps(value,separators=(',',':')).encode();ts=int(time.time())
            sig=hmac.new(SECRET.encode(),str(ts).encode()+b'.'+raw,hashlib.sha256).hexdigest() if valid else '0'*64
            return c.post('/payment-qa/stripe-events',base_url=BASE,data=raw,content_type='application/json',headers={'X-Forwarded-Proto':'https','Stripe-Signature':f't={ts},v1={sig}'})
        self.assertEqual(webhook(event,False).status_code,400)
        wrong=json.loads(json.dumps(event));wrong['data']['object']['amount_total']=CENTS-1
        self.assertEqual(webhook(wrong).status_code,409)
        live=json.loads(json.dumps(event));live['livemode']=True
        self.assertEqual(webhook(live).status_code,400)
        self.assertFalse(send('/api/orders').json['orders'][0]['paid'])
        self.assertFalse(webhook(event).json['replay']);self.assertTrue(webhook(event).json['replay'])
        self.assertTrue(webhook(event|{'pending_webhooks':0}).json['replay'])
        # No return page was called. Only the valid webhook changed paid.
        self.assertTrue(send('/api/orders').json['orders'][0]['paid'])
        self.assertEqual(send('/qa/checkout/'+oid+'/stripe',{}).status_code,409)
        for action in ('approach','arrive','start','finish'):
            result=send('/qa-driver/orders/'+oid,{'action':action},headers=hdr|{'X-QA-CSRF':csrf});self.assertEqual(result.status_code,200,result.json)
        self.assertTrue(send('/qa-driver/orders/'+oid,{'action':'finish'},headers=hdr|{'X-QA-CSRF':csrf}).json['replayed'])
        evidence=send('/integrated/evidence').json
        self.assertEqual(evidence['order_count'],1);self.assertEqual(len(evidence['attempts']),1);self.assertEqual(len(evidence['events']),1)
        self.assertEqual(evidence['order']['server_status'],'finished')
        self.assertEqual(len([a for a in evidence['audit'] if a[1]=='paid']),1)
        self.assertEqual(send('/payment-qa/').status_code,200)
        print('CONTRACT_PASS: order retry/concurrency, manual assignment, owner card, confirmation gate, signed webhook/no return, replay, paid-gated completion')

    def test_existing_sandbox_webhook_provisioning(self):
        from integrated_webhook import ensure_webhook
        class Result:
            def __init__(self,data):self.data=data
            def to_dict(self):return self.data
        class Endpoints:
            def __init__(self):self.created=[]
            def list(self,params):return Result({'data':[]})
            def create(self,params,options):
                self.created.append((params,options))
                return Result({'id':'we_fixtureOnly','secret':'whsec_fixtureOnlyTest','livemode':False})
            def retrieve(self,ref):return Result({'id':ref,'url':'https://'+HOST+'/payment-qa/stripe-events','livemode':False,'status':'enabled'})
        endpoints=Endpoints()
        client=SimpleNamespace(v1=SimpleNamespace(webhook_endpoints=endpoints),raw_request=lambda *a:Result({'id':'acct_isolatedFixture'}))
        manual=dict(manual_id='we_fixtureOnly',manual_secret='whsec_fixtureOnlyTest')
        with psycopg.connect(DSN) as c:
            c.execute('DELETE FROM pd_integrated_webhook_config')
            self.assertEqual(ensure_webhook(c,'sk_test_existingFixture',HOST,'m'*48,client=client,**manual),'we_fixtureOnly')
            self.assertEqual(ensure_webhook(c,'sk_test_existingFixture',HOST,'m'*48,client=client,**manual),'we_fixtureOnly')
            self.assertEqual(len(endpoints.created),0)
            import hashlib
            self.assertEqual(c.execute('SELECT signing_secret_fingerprint FROM pd_integrated_webhook_config').fetchone()[0],hashlib.sha256(manual['manual_secret'].encode()).hexdigest())
            wrong=SimpleNamespace(v1=client.v1,raw_request=lambda *a:Result({'id':'acct_1TvmncEH2koZbp53'}))
            with self.assertRaisesRegex(RuntimeError,'dedicated_sandbox_account_required'):
                ensure_webhook(c,'sk_test_existingFixture',HOST,'m'*48,client=wrong,**manual)
            with self.assertRaisesRegex(RuntimeError,'sandbox_binding_required'):
                ensure_webhook(c,'sk_live_forbiddenFixture',HOST,'m'*48,client=client,**manual)
            self.assertEqual(len(endpoints.created),0)
            c.execute('DELETE FROM pd_integrated_webhook_config')

if __name__=='__main__':unittest.main()
