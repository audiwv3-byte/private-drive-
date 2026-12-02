"""Native closed-test order/GPS mount; trusted existing authentication stays intact."""
import hashlib,json,math,os,re,secrets,time,uuid
from pathlib import Path
import psycopg
from pd_closed_test_store import RELEASE,configure,enabled
from pd_native_auth_postgres_session_lifecycle import _digest

def migrate(url):
    url=configure(url)
    root=Path(__file__).parent
    names=('uat12_availability.sql','qa33_trip_controls.sql','uat12_remote_gps.sql','uat12_native_dispatch.sql')
    scripts=[(root/'migrations'/name).read_text() for name in names]
    fingerprint=hashlib.sha256('\n'.join(scripts).encode()).hexdigest()
    with psycopg.connect(url,connect_timeout=8) as db:
        db.execute('SELECT pg_advisory_xact_lock(773144912)')
        if db.execute('SELECT current_database()').fetchone()[0]!='private_drive_test':
            raise RuntimeError('Wrong test database')
        db.execute('''CREATE TABLE IF NOT EXISTS public.pd_uat12_schema_backups(
            release text PRIMARY KEY, fingerprint text NOT NULL,
            previous_functions jsonb NOT NULL, previous_constraints jsonb NOT NULL DEFAULT '[]',
            applied_at timestamptz NOT NULL DEFAULT now())''')
        db.execute('REVOKE ALL ON public.pd_uat12_schema_backups FROM PUBLIC')
        db.execute('''CREATE TABLE IF NOT EXISTS public.pd_uat12_role_events(
            id uuid PRIMARY KEY, actor_id text NOT NULL, user_id text NOT NULL,
            old_role text NOT NULL, new_role text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now())''')
        db.execute('REVOKE ALL ON public.pd_uat12_role_events FROM PUBLIC')
        row=db.execute('SELECT fingerprint FROM public.pd_uat12_schema_backups WHERE release=%s',(RELEASE,)).fetchone()
        if row:
            if row[0]!=fingerprint:raise RuntimeError('Closed-test migration fingerprint mismatch')
            return
        previous=db.execute('''SELECT pg_get_functiondef(p.oid) FROM pg_proc p
            JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'
            AND p.proname IN ('pd_native_pilot_order_state','pd_native_pilot_trip_action',
              'pd_qa27_write_gps','pd_qa27_dispatch_gps','pd_qa27_clear_finished_gps')''').fetchall()
        constraints=db.execute("SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='public.pd_native_order_assignments'::regclass AND contype='c'").fetchall()
        for name,script in zip(names,scripts):
            if name=='uat12_availability.sql' and db.execute("SELECT to_regprocedure('public.pd_native_pilot_availability_state(text,bigint,boolean)') IS NOT NULL").fetchone()[0]:
                continue
            assert script.startswith('BEGIN;') and script.rstrip().endswith('COMMIT;')
            db.execute(script.removeprefix('BEGIN;').rstrip().removesuffix('COMMIT;'))
        db.execute('INSERT INTO public.pd_uat12_schema_backups(release,fingerprint,previous_functions,previous_constraints) VALUES(%s,%s,%s,%s)',
            (RELEASE,fingerprint,json.dumps([row[0] for row in previous]),json.dumps(constraints)))

def mount(next_app,database_url,*,clock=time.time):
    database_url=configure(database_url)
    if os.getenv('PD_CLOSED_TEST_MIGRATE')=='YES':
        migrate(database_url)
    owner=os.getenv('PD_CLOSED_TEST_OWNER_USER_ID')
    if owner:
        # Private operator configuration only, never an HTTP bootstrap route.
        # Preserve the existing recent, verified phone-session requirement.
        from pd_native_auth_postgres_roles import bootstrap_owner_postgres
        with psycopg.connect(database_url,connect_timeout=4) as db:
            row=db.execute('SELECT role FROM native_auth_roles WHERE user_id=%s',(owner,)).fetchone()
            if row!=('admin',):
                secret=secrets.token_urlsafe(48)
                bootstrap_owner_postgres(db,owner,supplied_secret=secret,configured_secret=secret,now=int(clock()))
    from pd_native_orders_http import make_orders_app
    from pd_native_pilot_assignment import make_native_pilot_orders_app
    order_handler=make_orders_app(make_native_pilot_orders_app(next_app,database_url,clock=clock),
        database_url,clock=clock,qa_booking=True)

    def reply(start_response,code,data):
        raw=json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
        start_response(code,[('Content-Type','application/json; charset=utf-8'),
            ('Cache-Control','private, no-store'),('X-Content-Type-Options','nosniff'),
            ('Content-Length',str(len(raw)))])
        return [raw]

    def app(environ,start_response):
        path=environ.get('PATH_INFO','')
        gps=re.fullmatch(r'/native-pilot-orders/([0-9a-fA-F-]{36})/gps',path)
        if not enabled(database_url):
            if path.startswith(('/native-orders','/native-pilot-orders')):
                return reply(start_response,'503 Service Unavailable',{'error':'closed_test_disabled'})
            return next_app(environ,start_response)
        if path=='/closed-test/readiness':
            if environ.get('REQUEST_METHOD')!='GET':
                return reply(start_response,'405 Method Not Allowed',{'error':'method_not_allowed'})
            try:
                with psycopg.connect(database_url,connect_timeout=4,options='-c statement_timeout=4000') as db:
                    schema=db.execute('''SELECT to_regclass('public.pd_qa27_gps') IS NOT NULL
                        AND to_regclass('public.pd_native_order_quotes') IS NOT NULL
                        AND to_regprocedure('public.pd_validate_native_session(text,bigint)') IS NOT NULL
                        AND to_regprocedure('public.pd_uat12_assign_owner(text,uuid,text,bigint)') IS NOT NULL
                        AND has_table_privilege('public.pd_native_order_owners','SELECT')
                        AND has_table_privilege('public.pd_native_order_owners','INSERT')''').fetchone()[0]
                if not schema:raise ValueError()
                return reply(start_response,'200 OK',{'status':'ok','release':RELEASE,
                    'orders_enabled':True,'payments_enabled':False,'gps_enabled':True})
            except Exception:
                return reply(start_response,'503 Service Unavailable',{'error':'test_store_not_ready'})
        if path in ('/closed-test/participants/list','/closed-test/participants/role','/closed-test/dispatch/state','/closed-test/dispatch/assign'):
            if environ.get('REQUEST_METHOD')!='POST':
                return reply(start_response,'405 Method Not Allowed',{'error':'method_not_allowed'})
            raw_token=environ.get('HTTP_AUTHORIZATION','')
            token=raw_token[7:] if raw_token.startswith('Bearer ') else ''
            digest=_digest(token)
            if not digest or any(c.isspace() for c in token):
                return reply(start_response,'401 Unauthorized',{'error':'invalid_session'})
            try:
                with psycopg.connect(database_url,connect_timeout=4,options='-c statement_timeout=4000') as db:
                    principal=db.execute('SELECT user_id,server_role FROM public.pd_validate_native_session(%s,%s)',(digest,int(clock()))).fetchone()
                    if not principal:return reply(start_response,'401 Unauthorized',{'error':'invalid_session'})
                    if principal[1]!='admin':return reply(start_response,'403 Forbidden',{'error':'owner_required'})
                    size=int(environ.get('CONTENT_LENGTH','0'))
                    if not 0<size<=512 or environ.get('CONTENT_TYPE','').split(';')[0]!='application/json':
                        return reply(start_response,'400 Bad Request',{'error':'invalid_request'})
                    body=json.loads(environ['wsgi.input'].read(size))
                    if path=='/closed-test/dispatch/state':
                        if body!={}:return reply(start_response,'400 Bad Request',{'error':'invalid_request'})
                        rows=db.execute('''SELECT o.id::text,o.origin,o.destination,o.trip_date,o.trip_time,o.status,
                            n.user_id,a.pilot_user_id,q.quoted_total_cents
                            FROM public.pd_dispatch_orders o
                            LEFT JOIN public.pd_native_order_owners n ON n.order_id=o.id
                            LEFT JOIN public.pd_native_order_assignments a ON a.order_id=o.id
                            LEFT JOIN public.pd_native_order_quotes q ON q.order_id=o.id
                            ORDER BY o.created_at DESC,o.id LIMIT 100''').fetchall()
                        orders=[dict(zip(('order_id','from','to','trip_date','trip_time','status','passenger_id','driver_id','total_cents'),r)) for r in rows]
                        drivers=db.execute('''SELECT c.pilot_user_id,u.destination
                            FROM public.pd_pilot_assignment_candidates(%s) c
                            JOIN public.native_auth_users u ON u.id=c.pilot_user_id
                            JOIN public.pd_native_pilot_availability a ON a.pilot_user_id=c.pilot_user_id
                            WHERE a.online AND a.changed_at BETWEEN %s AND %s''',(int(clock()),int(clock())-120,int(clock())+10)).fetchall()
                        for item in orders:
                            item['gps']=db.execute('SELECT public.pd_qa27_dispatch_gps(%s,%s)',(item['order_id'],int(clock()))).fetchone()[0]
                        return reply(start_response,'200 OK',{'orders':orders,'drivers':[{'user_id':r[0],'label':r[1]} for r in drivers],'payment_mode':'disabled'})
                    if path=='/closed-test/dispatch/assign':
                        if not isinstance(body,dict) or set(body)!={'order_id','pilot_user_id'} or not isinstance(body['order_id'],str) or not isinstance(body['pilot_user_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}',body['pilot_user_id']):
                            return reply(start_response,'400 Bad Request',{'error':'invalid_request'})
                        oid=uuid.UUID(body['order_id'])
                        result=db.execute('SELECT public.pd_uat12_assign_owner(%s,%s,%s,%s)',(digest,oid,body['pilot_user_id'],int(clock()))).fetchone()[0]
                        error=result.get('error')
                        code={'invalid_session':'401 Unauthorized','owner_required':'403 Forbidden','order_not_found':'404 Not Found','pilot_not_eligible':'409 Conflict','assignment_conflict':'409 Conflict'}.get(error,'200 OK')
                        return reply(start_response,code,result)
                    if path.endswith('/list'):
                        if body!={}:return reply(start_response,'400 Bad Request',{'error':'invalid_request'})
                        rows=db.execute('''SELECT u.id,u.channel,u.destination,coalesce(r.role,'passenger')
                            FROM native_auth_users u LEFT JOIN native_auth_roles r ON r.user_id=u.id
                            ORDER BY u.created_at DESC,u.id LIMIT 50''').fetchall()
                        return reply(start_response,'200 OK',{'participants':[dict(zip(('user_id','channel','destination','role'),row)) for row in rows]})
                    if not isinstance(body,dict) or set(body)!={'user_id','role'} or body['role'] not in ('pilot','passenger') or not isinstance(body['user_id'],str) or not 1<=len(body['user_id'])<=160:
                        return reply(start_response,'400 Bad Request',{'error':'invalid_request'})
                    uid,role=body['user_id'],body['role']
                    if uid==principal[0]:return reply(start_response,'403 Forbidden',{'error':'cannot_change_owner'})
                    db.execute('SELECT pg_advisory_xact_lock(773144913)')
                    if not db.execute('SELECT 1 FROM native_auth_users WHERE id=%s',(uid,)).fetchone():
                        return reply(start_response,'404 Not Found',{'error':'account_not_found'})
                    existing=db.execute('SELECT role FROM native_auth_roles WHERE user_id=%s FOR UPDATE',(uid,)).fetchone()
                    if existing and existing[0] not in ('pilot','passenger'):
                        return reply(start_response,'403 Forbidden',{'error':'privileged_account'})
                    if role=='pilot' and existing!=('pilot',) and db.execute("SELECT count(*) FROM native_auth_roles WHERE role='pilot'").fetchone()[0]>=3:
                        return reply(start_response,'409 Conflict',{'error':'three_driver_limit'})
                    db.execute('''INSERT INTO native_auth_roles(user_id,role) VALUES(%s,%s)
                        ON CONFLICT(user_id) DO UPDATE SET role=EXCLUDED.role''',(uid,role))
                    db.execute('''INSERT INTO public.pd_uat12_role_events(id,actor_id,user_id,old_role,new_role)
                        VALUES(%s,%s,%s,%s,%s)''',(uuid.uuid4(),principal[0],uid,existing[0] if existing else 'passenger',role))
                return reply(start_response,'200 OK',{'updated':True,'user_id':uid,'role':role,'identity_approval_required':role=='pilot'})
            except (ValueError,TypeError,KeyError):
                return reply(start_response,'400 Bad Request',{'error':'invalid_request'})
            except Exception:
                return reply(start_response,'503 Service Unavailable',{'error':'storage_unavailable'})
        if not gps:
            return order_handler(environ,start_response)
        if environ.get('REQUEST_METHOD')!='POST':
            return reply(start_response,'405 Method Not Allowed',{'error':'method_not_allowed'})
        token=environ.get('HTTP_AUTHORIZATION','')
        token=token[7:] if token.startswith('Bearer ') else ''
        digest=_digest(token)
        if not digest or any(c.isspace() for c in token):
            return reply(start_response,'401 Unauthorized',{'error':'invalid_session'})
        try:
            size=int(environ.get('CONTENT_LENGTH','0'))
            if not 0<size<=1024 or environ.get('CONTENT_TYPE','').split(';')[0]!='application/json':raise ValueError()
            body=json.loads(environ['wsgi.input'].read(size))
            if not isinstance(body,dict) or type(body.get('enabled')) is not bool or type(body.get('captured_at')) is not int:raise ValueError()
            active=body['enabled']
            keys={'enabled','captured_at','latitude','longitude'} if active else {'enabled','captured_at'}
            if set(body)!=keys or not 0<body['captured_at']<2**63:raise ValueError()
            lat,lon=body.get('latitude'),body.get('longitude')
            if active and (any(type(x) not in (int,float) or not math.isfinite(x) for x in (lat,lon)) or abs(lat)>90 or abs(lon)>180):raise ValueError()
            order_id=uuid.UUID(gps[1])
        except (ValueError,TypeError,KeyError,AttributeError):
            return reply(start_response,'400 Bad Request',{'error':'invalid_fix'})
        try:
            with psycopg.connect(database_url,connect_timeout=4,options='-c statement_timeout=4000') as db:
                result=db.execute('SELECT public.pd_qa27_write_gps(%s,%s,%s,%s,%s,%s,%s)',
                    (digest,order_id,active,lat,lon,body['captured_at'],int(clock()))).fetchone()[0]
            code={'invalid_session':'401 Unauthorized','pilot_required':'403 Forbidden',
                  'order_not_found':'404 Not Found','inactive_order':'409 Conflict',
                  'stale_fix':'409 Conflict','invalid_fix':'400 Bad Request'}.get(result.get('error'),'200 OK')
            return reply(start_response,code,result)
        except Exception:
            return reply(start_response,'503 Service Unavailable',{'error':'storage_unavailable'})
    return app
