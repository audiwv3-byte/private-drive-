"""Use the already configured test key in-place. Never read or rotate live keys.

The endpoint signing secret is stored only in the dedicated QA DB; HTTP runtime
may SELECT it, but cannot change that configuration. No secret is logged.
"""
import hashlib,re,hmac
from hosted_app import HOST

def ensure_webhook(c,key,host,marker,*,client=None,manual_id='',manual_secret=''):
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
    manual=bool(manual_id or manual_secret)
    if manual and (not re.fullmatch(r'we_[A-Za-z0-9]+',manual_id) or not re.fullmatch(r'whsec_[A-Za-z0-9_]+',manual_secret)):
        raise RuntimeError('manual_webhook_configuration_required')
    try:
        account=request('account_read',lambda:client.raw_request('get','/v1/account'))
        binding=account.get('id','')
        if not re.fullmatch(r'acct_[A-Za-z0-9]+',binding) or binding=='acct_1TvmncEH2koZbp53':
            raise RuntimeError('dedicated_sandbox_account_required')
    except RuntimeError as exc:
        if str(exc)!='sandbox_account_read_HTTP_403':raise
        # Account metadata permission is not necessary for payment integration.
        # Prove continuity with this lab's previously paid Sandbox Checkout,
        # using only the already-permitted Checkout read API and exact DB row.
        previous=c.execute('SELECT oid,session FROM pd_payment_lab_order WHERE slot=1 AND paid AND confirmed').fetchone()
        if not previous or not previous[1]:raise RuntimeError('paid_sandbox_binding_required')
        paid=request('checkout_binding',lambda:client.v1.checkout.sessions.retrieve(previous[1]))
        if (paid.get('id')!=previous[1] or paid.get('livemode') is not False or paid.get('mode')!='payment' or
            paid.get('payment_status')!='paid' or paid.get('currency')!='eur' or paid.get('amount_total')!=11000 or
            paid.get('client_reference_id')!=str(previous[0]) or paid.get('metadata',{}).get('pd_flow')!='mini_entry_qa' or
            paid.get('metadata',{}).get('pd_order_id')!=str(previous[0])):
            raise RuntimeError('paid_sandbox_binding_mismatch')
        binding='verified-paid-checkout:'+previous[1]
    saved=c.execute('SELECT account_id,endpoint_id,endpoint_url,key_fingerprint,signing_secret FROM pd_integrated_webhook_config WHERE singleton').fetchone()
    if saved:
        if saved[0]!=binding or saved[2:4]!=(url,fingerprint):raise RuntimeError('sandbox_binding_changed')
        if manual:
            if saved[1]!=manual_id or not hmac.compare_digest(saved[4],manual_secret):raise RuntimeError('sandbox_binding_changed')
            return saved[1]
        try:endpoint=request('endpoint_read',lambda:client.v1.webhook_endpoints.retrieve(saved[1]))
        except RuntimeError as exc:
            if str(exc)!='sandbox_endpoint_read_HTTP_403':raise
            # Callback verification needs the previously saved signing secret,
            # not ongoing administrative read permission on Stripe endpoints.
            return saved[1]
        if endpoint.get('url')!=url or endpoint.get('livemode') is not False or endpoint.get('status')!='enabled':raise RuntimeError('sandbox_endpoint_changed')
        return saved[1]
    label=hashlib.sha256(marker.encode()).hexdigest()
    if manual:
        # This binds owner-provided configuration; a real signed Stripe receipt
        # is still mandatory. No API-key permission or paid flag is changed.
        c.execute('INSERT INTO pd_integrated_webhook_config VALUES(true,%s,%s,%s,%s,%s)',
            (binding,manual_id,url,fingerprint,manual_secret))
        print('INTEGRATED_QA_WEBHOOK_OWNER_CONFIGURED sandbox_only=true receipt_verified=false',flush=True)
        return manual_id
    try:endpoints=request('endpoint_list',lambda:client.v1.webhook_endpoints.list({'limit':100}))
    except RuntimeError as exc:
        if str(exc)!='sandbox_endpoint_list_HTTP_403':raise
        endpoints={'data':[]}  # Creation still must be separately authorized by Stripe.
    if any(e.get('url')==url or e.get('metadata',{}).get('pd_integrated_marker')==label for e in endpoints.get('data',[])):
        raise RuntimeError('sandbox_endpoint_recovery_required')
    endpoint=request('endpoint_create',lambda:client.v1.webhook_endpoints.create({'url':url,'enabled_events':['checkout.session.completed','checkout.session.async_payment_succeeded'],
        'api_version':'2026-11-18.endive','description':'PRIVATE DRIVE single synthetic integrated QA trip',
        'metadata':{'pd_integrated_marker':label}},options={'idempotency_key':'pd-integrated-webhook:v1:'+label}))
    if endpoint.get('livemode') is not False or not re.fullmatch(r'whsec_[A-Za-z0-9_]+',endpoint.get('secret','')):raise RuntimeError('sandbox_endpoint_required')
    c.execute('INSERT INTO pd_integrated_webhook_config VALUES(true,%s,%s,%s,%s,%s)',
        (binding,endpoint['id'],url,fingerprint,endpoint['secret']))
    print('INTEGRATED_QA_WEBHOOK_CONFIGURED sandbox_only=true',flush=True)
    return endpoint['id']
