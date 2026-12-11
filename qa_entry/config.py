"""Fail-closed configuration for the separate Telegram ENTRY QA service."""
import os,re
from pathlib import Path
import certifi
from psycopg.conninfo import conninfo_to_dict, make_conninfo

BOT_ID=9147496156  # @Privatdraivbot, normal Telegram network
DATABASE='pd_mini_entry_qa_20261211'
OWNER='pd_mini_entry_qa_owner'
RUNTIME='pd_mini_entry_qa_runtime'
INSTANCE_PREFIX='dpg-dc00pubm8hqs7397rblg-a'
CANDIDATE='5528bef4034115776be774611675ab226210677a8ac2c963cee37614409a7ceb'
SOURCE_CANDIDATE='626d458bfdef513a8dca2eabe2d46bc25b5bd8e4d7ce6e0ce3fa49aecc83a43c'
ROOT=Path(__file__).resolve().parent

def config():
    flags={'PD_ENTRY_QA':'1','PD_PAYMENT_MODE':'disabled','PD_NATIVE_SMS_LIVE':'NO','PD_ENTRY_ORDERS':'disabled','PD_ENTRY_NOTIFICATIONS':'disabled'}
    if any(os.getenv(k)!=v for k,v in flags.items()):raise RuntimeError('qa_flags_required')
    forbidden=('BOT_TOKEN','TELEGRAM_BOT_TOKEN','STRIPE_SECRET_KEY','TWILIO_AUTH_TOKEN','PAYPAL_CLIENT_SECRET')
    if any(os.getenv(k) for k in forbidden):raise RuntimeError('provider_credentials_forbidden')
    host=os.getenv('RENDER_EXTERNAL_HOSTNAME','')
    if not re.fullmatch(r'private-drive-mini-passenger-entry-qa(?:-[a-z0-9]+)?[.]onrender[.]com',host):raise RuntimeError('dedicated_qa_host_required')
    tester=os.getenv('PD_ENTRY_TESTER_ID','')
    marker=os.getenv('PD_ENTRY_INSTANCE','');password=os.getenv('PD_ENTRY_RUNTIME_PASSWORD','')
    if not re.fullmatch(r'[1-9][0-9]{0,15}',tester):raise RuntimeError('tester_required')
    if not re.fullmatch(r'[A-Za-z0-9+/=_-]{32,100}',marker) or not re.fullmatch(r'[A-Za-z0-9+/=_-]{32,100}',password):raise RuntimeError('platform_generated_values_required')
    target=os.getenv('PD_ENTRY_VERIFIED_DB_HOST','')
    if target!=INSTANCE_PREFIX+'.frankfurt-postgres.render.com':raise RuntimeError('approved_tls_hostname_required')
    ready=os.getenv('PD_ENTRY_RUNTIME_DSN','')
    if ready:
        cf=conninfo_to_dict(ready)
        if (set(cf)-{'host','port','dbname','user','password','sslmode','sslrootcert','connect_timeout'}
            or cf.get('host')!=target or cf.get('dbname')!=DATABASE or cf.get('user')!=RUNTIME
            or cf.get('port')!='5432' or cf.get('sslmode')!='verify-full' or cf.get('sslrootcert')!=certifi.where()):
            raise RuntimeError('runtime_dsn_mismatch')
        if os.getenv('PD_ENTRY_BOOTSTRAP_DATABASE_URL'):raise RuntimeError('bootstrap_credential_must_be_removed')
        return dict(host=host,origin='https://'+host,tester=int(tester),marker=marker,password=password,runtime=ready)
    original=conninfo_to_dict(os.getenv('PD_ENTRY_BOOTSTRAP_DATABASE_URL',''))
    if set(original)-{'host','port','dbname','user','password','sslmode','sslrootcert'}:raise RuntimeError('db_overrides_forbidden')
    if original.get('dbname')!='private_drive_test' or original.get('user')!='private_drive_test_user' or original.get('host','').split('.')[0]!=INSTANCE_PREFIX:
        raise RuntimeError('approved_test_instance_required')
    base=dict(host=target,port=original.get('port','5432'),password=original.get('password',''),
              sslmode='verify-full',sslrootcert=certifi.where(),connect_timeout=8)
    if base['port']!='5432' or not base['password']:raise RuntimeError('invalid_test_connection')
    admin=make_conninfo(**base,dbname='private_drive_test',user='private_drive_test_user')
    setup=make_conninfo(**base,dbname=DATABASE,user='private_drive_test_user')
    runtime=make_conninfo(**(base|{'password':password}),dbname=DATABASE,user=RUNTIME)
    return dict(host=host,origin='https://'+host,tester=int(tester),marker=marker,password=password,admin=admin,setup=setup,runtime=runtime)
