"""One-time local configuration. No credentials in arguments, logs or GitHub."""
import getpass, hashlib, json, os, re, sqlite3, sys, tempfile, warnings
from pathlib import Path
from contextlib import closing

def require(test, message):
    if not test:
        raise SystemExit(message)

def main():
    os.umask(0o077)
    home=Path.home()
    release=home/'PD_Booking_43c6ec7a57996b2c'
    require(home==Path('/home/wilsonpark') and sys.version_info[:2]==(3,13),'Check Python and account')
    for name,expected in {
        'pd_booking.py':'06025217b977c8f27673813079d6197d122ae18ef5bac7a97361dec4fe58beb7',
        'pd_booking_oidc.py':'0270b446ee63cc343b03227bb16188d5c56a88ddfa3927633f50ec873c3ddfc7',
        'booking.html':'0fdfd200f8a1a16de8c171ba6c5260eee39b2830fa7dd9f3b3bdab9ef0df3f9c'
    }.items():
        require(hashlib.sha256((release/name).read_bytes()).hexdigest()==expected,'Release mismatch')
    libs=[p for p in home.glob('PD_BOOKING_AUTH_*') if (p/'jwt/__init__.py').is_file() and not (p/'cryptography').exists()]
    require(libs,'PyJWT directory missing')
    lib=max(libs,key=lambda p:p.stat().st_mtime)
    sys.path[:0]=[str(release),str(lib)]
    import jwt
    from pd_booking import create,TelegramOidc,HOST
    require(jwt.__version__=='2.15.1' and 'RS256' in jwt.algorithms.get_default_algorithms(),'Check JWT')
    db=home/'euro_baltic_transfer/PRIVATE_DRIVE_MiniApp_2026_10_18/orders.db'
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as conn:
        columns={r[1] for r in conn.execute('PRAGMA table_info(orders)')}
        require(set('id telegram_id order_type origin destination trip_date trip_time passengers passenger_count_confirmed luggage details status payment_method request_key request_fingerprint ride_service updated_at'.split())<=columns,'Check orders columns')
        require(any(r[1]=='pd_order_request_key' and r[2] for r in conn.execute('PRAGMA index_list(orders)')),'Check unique index')
    require(os.access(db,os.W_OK) and os.access(db.parent,os.W_OK),'Check database permissions')
    config=home/'.pd_booking'
    config.mkdir(mode=0o700,exist_ok=True)
    require(not config.is_symlink() and not config.stat().st_mode & 0o077,'Check private directory')
    target=config/'client.json'
    require(not target.exists(),'Configuration already exists. No changes.')
    with tempfile.TemporaryDirectory(dir=config) as folder:
        oidc=TelegramOidc('10000000','offline')
        require(any(k.algorithm_name=='RS256' for k in oidc.keys.get_signing_keys()),'Check Telegram connectivity')
        app=create(db,Path(folder),oidc)
        require(app.test_client().get('/booking/review',base_url=HOST).status_code==410,'Check booking routes')
    print('SERVER CHECK OK')
    require(sys.stdin.isatty(),'Run directly from an interactive console')
    warnings.simplefilter('error',getpass.GetPassWarning)
    cid=input('Login Widget Client ID: ').strip()
    require(re.fullmatch('[1-9][0-9]{4,19}',cid) and cid!='9119865899','Invalid or QA ID')
    secret=getpass.getpass('Login Widget Client Secret (hidden): ').strip()
    require(16<=len(secret)<=512 and secret.isascii() and secret.isprintable() and not re.match(r'^\d+:',secret) and not any(c.isspace() for c in secret),'Check Client Secret format')
    with target.open('x') as out:
        json.dump(dict(client_id=cid,client_secret=secret,library=lib.name),out)
    print('CONFIG SAVED. No reload.')
if __name__=='__main__':
    main()
