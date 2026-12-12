"""Use the already configured test key in-place. Never read or rotate live keys.

The endpoint signing secret is stored only in the dedicated QA DB; HTTP runtime
may SELECT it, but cannot change that configuration. No secret is logged.
"""
import hashlib,re
from hosted_app import HOST

def ensure_webhook(c,key,host,marker,*,client=None):
    import stripe
    if not re.fullmatch(r'(?:rk|sk)_test_[A-Za-z0-9_]+',key) or not re.fullmatch(HOST,host):raise RuntimeError('sandbox_binding_required')
    client=client or stripe.StripeClient(key,stripe_version='2026-11-18.endive',max_network_retries=1)
    def request(label,operation):
        try:return operation().to_dict()
        except stripe.StripeError as e:
            status=e.http_status if type(e.http_status) is int else 0
            raise RuntimeError('sandbox_'+label+'_HTTP_'+str(status)) from None
    fingerprint=hashlib.sha256(key.encode()).hexdigest()
    url='https://'+host+'/payment-qa/stripe-events'
    account=request('account_read',lambda:client.raw_request('get','/v1/account'))
    if not re.fullmatch(r'acct_[A-Za-z0-9]+',account.get('id','')) or account['id']=='acct_1TvmncEH2koZbp53':
        raise RuntimeError('dedicated_sandbox_account_required')
    saved=c.execute('SELECT account_id,endpoint_id,endpoint_url,key_fingerprint FROM pd_integrated_webhook_config WHERE singleton').fetchone()
    if saved:
        if saved[0]!=account['id'] or saved[2:]!=(url,fingerprint):raise RuntimeError('sandbox_binding_changed')
        endpoint=request('endpoint_read',lambda:client.v1.webhook_endpoints.retrieve(saved[1]))
        if endpoint.get('url')!=url or endpoint.get('livemode') is not False or endpoint.get('status')!='enabled':raise RuntimeError('sandbox_endpoint_changed')
        return saved[1]
    label=hashlib.sha256(marker.encode()).hexdigest()
    endpoints=request('endpoint_list',lambda:client.v1.webhook_endpoints.list({'limit':100}))
    if any(e.get('url')==url or e.get('metadata',{}).get('pd_integrated_marker')==label for e in endpoints.get('data',[])):
        raise RuntimeError('sandbox_endpoint_recovery_required')
    endpoint=request('endpoint_create',lambda:client.v1.webhook_endpoints.create({'url':url,'enabled_events':['checkout.session.completed','checkout.session.async_payment_succeeded'],
        'api_version':'2026-11-18.endive','description':'PRIVATE DRIVE single synthetic integrated QA trip',
        'metadata':{'pd_integrated_marker':label}},options={'idempotency_key':'pd-integrated-webhook:v1:'+label}))
    if endpoint.get('livemode') is not False or not re.fullmatch(r'whsec_[A-Za-z0-9_]+',endpoint.get('secret','')):raise RuntimeError('sandbox_endpoint_required')
    c.execute('INSERT INTO pd_integrated_webhook_config VALUES(true,%s,%s,%s,%s,%s)',
        (account['id'],endpoint['id'],url,fingerprint,endpoint['secret']))
    print('INTEGRATED_QA_WEBHOOK_CONFIGURED sandbox_only=true',flush=True)
    return endpoint['id']
