"""Create only the dedicated payment lab database; no changes to any old table."""
import os,re,sys
from pathlib import Path
import certifi,psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from runtime import DATABASE,RUNTIME,EXPECTED_HOST,HOST,FLAGS
from hosted_app import BOT

OWNER='pd_mini_payment_qa_owner'
ADMIN='private_drive_test_user'
ADMIN_DB='private_drive_test'
PREFIX=EXPECTED_HOST.split('.')[0]

def configure(e):
    if any(e.get(k)!=v for k,v in FLAGS.items()):raise RuntimeError('qa_flags')
    if not re.fullmatch(HOST,e.get('RENDER_EXTERNAL_HOSTNAME','')):raise RuntimeError('wrong_hostname')
    source=conninfo_to_dict(e.get('PD_PAYMENT_BOOTSTRAP_DATABASE_URL',''))
    if (set(source)-{'host','port','dbname','user','password','sslmode','sslrootcert'} or
        tuple(source.get(k) for k in ('dbname','user'))!=(ADMIN_DB,ADMIN) or
        source.get('host','').split('.')[0]!=PREFIX or source.get('port','5432')!='5432' or not source.get('password')):
        raise RuntimeError('qa_cluster_binding_mismatch')
    instance=e.get('PD_PAYMENT_INSTANCE','')
    password=e.get('PD_PAYMENT_RUNTIME_PASSWORD','')
    tester=e.get('PD_PAYMENT_TESTER_ID','')
    key=e.get('PD_PAYMENT_STRIPE_TEST_KEY','')
    if (not re.fullmatch(r'[A-Za-z0-9+/=_-]{32,100}',instance) or not re.fullmatch(r'[A-Za-z0-9+/=_-]{32,100}',password) or
        not re.fullmatch(r'[1-9][0-9]{0,15}',tester) or not re.fullmatch(r'(?:rk|sk)_test_[A-Za-z0-9_]+',key)):
        raise RuntimeError('dedicated_generated_config_missing')
    common=dict(host=EXPECTED_HOST,port=5432,sslmode='verify-full',sslrootcert=certifi.where(),connect_timeout=8)
    admin=lambda db: make_conninfo(**common,dbname=db,user=ADMIN,password=source['password'])
    runtime=make_conninfo(**common,dbname=DATABASE,user=RUNTIME,password=password)
    return admin,runtime,(instance,BOT,int(tester)),password

def provision(env):
    admin,runtime,marker,password=configure(env)
    guard='SELECT current_database(),current_user,ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()'
    get_marker='SELECT instance,bot_id,tester FROM public.pd_payment_lab_marker WHERE singleton'
    with psycopg.connect(admin(ADMIN_DB),autocommit=True) as db:
        if db.execute(guard).fetchone()!=(ADMIN_DB,ADMIN,True):raise RuntimeError('bootstrap_connection_mismatch')
        db.execute('SELECT pg_advisory_lock(8952865701)')
        exists=db.execute('SELECT 1 FROM pg_database WHERE datname=%s',(DATABASE,)).fetchone() is not None
        if exists:
            with psycopg.connect(admin(DATABASE)) as c:
                if c.execute(guard).fetchone()!=(DATABASE,ADMIN,True) or c.execute(get_marker).fetchone()!=marker:
                    raise RuntimeError('existing_marker_mismatch')
        else:
            for role,login in ((OWNER,False),(RUNTIME,True)):
                if db.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(role,)).fetchone() is not None:
                    raise RuntimeError('role_exists_without_verified_database')
                opts=sql.SQL('LOGIN PASSWORD {} CONNECTION LIMIT 4').format(sql.Literal(password)) if login else sql.SQL('NOLOGIN')
                db.execute(sql.SQL('CREATE ROLE {} {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION').format(sql.Identifier(role),opts))
            db.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(OWNER),sql.Identifier(ADMIN)))
            db.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(DATABASE),sql.Identifier(OWNER)))
            db.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(DATABASE)))
            db.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(DATABASE),sql.Identifier(RUNTIME)))
            with psycopg.connect(admin(DATABASE)) as c:
                if c.execute(guard).fetchone()!=(DATABASE,ADMIN,True):raise RuntimeError('schema_destination_mismatch')
                c.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(OWNER)))
                c.execute(Path(__file__).with_name('schema.sql').read_text())
                c.execute('INSERT INTO public.pd_payment_lab_marker VALUES(true,%s,%s,%s)',marker)
        if env.get('PD_PAYMENT_INTEGRATED_QA')=='1':
            with psycopg.connect(admin(DATABASE)) as c:
                if c.execute(guard).fetchone()!=(DATABASE,ADMIN,True) or c.execute(get_marker).fetchone()!=marker:
                    raise RuntimeError('existing_marker_mismatch')
                c.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(OWNER)))
                c.execute(Path(__file__).with_name('integrated_schema.sql').read_text())
                from integrated_webhook import ensure_webhook
                ensure_webhook(c,env['PD_PAYMENT_STRIPE_TEST_KEY'],env['RENDER_EXTERNAL_HOSTNAME'],marker[0],
                    manual_id=env.get('PD_PAYMENT_MANUAL_WEBHOOK_ID',''),manual_secret=env.get('PD_PAYMENT_MANUAL_WEBHOOK_SECRET',''))
        with psycopg.connect(runtime) as c:
            if c.execute(guard).fetchone()!=(DATABASE,RUNTIME,True) or c.execute(get_marker).fetchone()!=marker:
                raise RuntimeError('restricted_runtime_mismatch')
            if c.execute("SELECT has_table_privilege(current_user,'public.pd_payment_lab_marker','UPDATE'), has_table_privilege(current_user,'public.pd_payment_lab_order','DELETE')").fetchone()!=(False,False):
                raise RuntimeError('overprivileged_runtime')
            previous=c.execute('SELECT oid,session FROM public.pd_payment_lab_order WHERE slot=1 AND paid AND confirmed').fetchone()
            if previous and re.fullmatch(r'cs_test_[A-Za-z0-9_]{8,190}',previous[1] or ''):
                # Synthetic object identifiers only, after DB/role/TLS/marker checks.
                # No credentials, Checkout URL, identity proof or personal data.
                print('PAYMENT_QA_PRIOR_PAID_BINDING order='+str(previous[0])+' session='+previous[1],flush=True)
    return runtime

if __name__=='__main__':
    try: os.environ['PD_PAYMENT_QA_DSN']=provision(os.environ)
    except Exception as exc:
        allowed={'qa_flags','wrong_hostname','qa_cluster_binding_mismatch','dedicated_generated_config_missing',
            'bootstrap_connection_mismatch','existing_marker_mismatch','role_exists_without_verified_database',
            'schema_destination_mismatch','restricted_runtime_mismatch','overprivileged_runtime',
            'sandbox_binding_required','dedicated_sandbox_account_required','sandbox_binding_changed',
            'sandbox_endpoint_changed','sandbox_endpoint_recovery_required','sandbox_endpoint_required',
            'paid_sandbox_binding_required','paid_sandbox_binding_mismatch','manual_webhook_configuration_required'}
        safe_reason=str(exc) in allowed or re.fullmatch(r'sandbox_(?:account_read|endpoint_read|endpoint_list|endpoint_create|checkout_binding)_HTTP_[0-9]{1,3}',str(exc))
        reason=str(exc) if type(exc) is RuntimeError and safe_reason else type(exc).__name__
        status=getattr(exc,'http_status',None)
        if type(status) is int:reason+='_HTTP_'+str(status)
        print('PAYMENT_QA_BOOTSTRAP_BLOCKED '+reason,file=sys.stderr)
        raise SystemExit(1) from None
    os.environ.pop('PD_PAYMENT_BOOTSTRAP_DATABASE_URL',None)
    os.environ.pop('PD_PAYMENT_RUNTIME_PASSWORD',None)
    os.environ.pop('PD_PAYMENT_MANUAL_WEBHOOK_ID',None)
    os.environ.pop('PD_PAYMENT_MANUAL_WEBHOOK_SECRET',None)
    port=os.getenv('PORT','10000')
    if not port.isdecimal() or not 1024<int(port)<65536:raise SystemExit('invalid_port')
    os.execvp('gunicorn',['gunicorn','--chdir','payment-hosted-qa','--workers','1','--threads','4','--bind','0.0.0.0:'+port,'--access-logfile','/dev/null','runtime:create()'])
