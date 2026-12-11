"""Create only our new logical QA database/roles, never alter old tables."""
import sys,hashlib
import psycopg
from psycopg import sql
from config import config,DATABASE,OWNER,RUNTIME,CANDIDATE,BOT_ID

def provision():
    cfg=config()
    with psycopg.connect(cfg['admin'],autocommit=True) as db:
        state=db.execute("SELECT current_database(),current_user,ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()").fetchone()
        if state!=('private_drive_test','private_drive_test_user',True):raise RuntimeError('bootstrap_identity_mismatch')
        if db.execute('SELECT 1 FROM pg_database WHERE datname=%s',(DATABASE,)).fetchone():
            # Existing data must match before any credential or role change.
            with psycopg.connect(cfg['setup']) as existing:
                if existing.execute('SELECT instance,candidate_sha,bot_id FROM public.pd_entry_marker WHERE singleton').fetchone()!=(cfg['marker'],CANDIDATE,BOT_ID):
                    raise RuntimeError('existing_database_marker_mismatch')
        for role,login in ((OWNER,False),(RUNTIME,True)):
            old=db.execute('SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=%s',(role,)).fetchone()
            if old:
                if old!=(login,False,False,False):raise RuntimeError('existing_role_mismatch')
            else:
                command=sql.SQL('CREATE ROLE {} '+('LOGIN' if login else 'NOLOGIN')+' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION')
                db.execute(command.format(sql.Identifier(role)))
                if login:db.execute(sql.SQL('ALTER ROLE {} PASSWORD {} CONNECTION LIMIT 4').format(sql.Identifier(role),sql.Literal(cfg['password'])))
        db.execute(sql.SQL('GRANT {} TO private_drive_test_user').format(sql.Identifier(OWNER)))
        if not db.execute('SELECT 1 FROM pg_database WHERE datname=%s',(DATABASE,)).fetchone():
            db.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(DATABASE),sql.Identifier(OWNER)))
        db.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(DATABASE)))
        db.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(DATABASE),sql.Identifier(RUNTIME)))
    with psycopg.connect(cfg['setup']) as db:
        db.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(OWNER)))
        db.execute('REVOKE ALL ON SCHEMA public FROM PUBLIC')
        db.execute('''CREATE TABLE IF NOT EXISTS public.pd_entry_marker(
          singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),instance text NOT NULL,
          candidate_sha text NOT NULL,bot_id bigint NOT NULL)''')
        db.execute('''CREATE TABLE IF NOT EXISTS public.pd_entry_testers(
          telegram_id bigint PRIMARY KEY,label text NOT NULL,enabled boolean NOT NULL DEFAULT true)''')
        db.execute('''CREATE TABLE IF NOT EXISTS public.pd_entry_launches(
          proof_hash text NOT NULL,path text NOT NULL,verified_at timestamptz NOT NULL DEFAULT now(),
          auth_date bigint NOT NULL,PRIMARY KEY(proof_hash,path))''')
        db.execute('''CREATE TABLE IF NOT EXISTS public.pd_entry_orders(
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,telegram_id bigint NOT NULL,
          origin text NOT NULL,destination text NOT NULL,status text NOT NULL,
          trip_date text NOT NULL,trip_time text NOT NULL,price text NOT NULL DEFAULT '')''')
        db.execute('''CREATE TABLE IF NOT EXISTS public.pd_entry_assigned_pilots(
          order_id bigint PRIMARY KEY REFERENCES public.pd_entry_orders(id),name text NOT NULL,
          vehicle text NOT NULL,vehicle_year integer NOT NULL,plate text NOT NULL,
          photo bytea,photo_type text)''')
        old=db.execute('SELECT instance,candidate_sha,bot_id FROM public.pd_entry_marker WHERE singleton').fetchone()
        if old is None:
            db.execute('INSERT INTO public.pd_entry_marker VALUES(true,%s,%s,%s)',(cfg['marker'],CANDIDATE,BOT_ID))
        elif old!=(cfg['marker'],CANDIDATE,BOT_ID):raise RuntimeError('marker_mismatch')
        existing=db.execute('SELECT telegram_id FROM public.pd_entry_testers').fetchall()
        if existing and existing!=[(cfg['tester'],)]:raise RuntimeError('tester_allowlist_mismatch')
        db.execute("INSERT INTO public.pd_entry_testers VALUES(%s,'QA Passenger',true) ON CONFLICT DO NOTHING",(cfg['tester'],))
        db.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(sql.Identifier(RUNTIME)))
        db.execute(sql.SQL('GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}').format(sql.Identifier(RUNTIME)))
        db.execute(sql.SQL('GRANT INSERT ON public.pd_entry_launches TO {}').format(sql.Identifier(RUNTIME)))
    # Verify the runtime credential and actual TLS before the HTTP process exists.
    with psycopg.connect(cfg['runtime']) as db:
        actual=db.execute('SELECT current_database(),current_user,ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()').fetchone()
        if actual!=(DATABASE,RUNTIME,True):raise RuntimeError('runtime_identity_or_tls_mismatch')
        if db.execute("SELECT has_table_privilege(current_user,'public.pd_entry_orders','INSERT,UPDATE,DELETE')").fetchone()!=(False,):
            raise RuntimeError('runtime_orders_must_be_read_only')
    print('ENTRY_QA_DATABASE_READY isolated=true tls_verified=true orders=disabled',flush=True)

if __name__=='__main__':
    try:provision()
    except Exception as exc:
        # Never output libpq exception text, DSNs, values or credentials.
        print('ENTRY_QA_BOOTSTRAP_BLOCKED '+type(exc).__name__,file=sys.stderr)
        raise SystemExit(1)
