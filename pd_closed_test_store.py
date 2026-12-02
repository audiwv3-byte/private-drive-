"""Explicit closed-test database guard. Never accepts production or arbitrary hosts."""
import os
from psycopg.conninfo import conninfo_to_dict

RESOURCE='dpg-dc00pubm8hqs7397rblg-a'
RELEASE='uat12-orders-gps-20261202-v1'
def target(url):
    try:
        value=conninfo_to_dict(url.rstrip('\r\n'))
    except Exception:
        return None
    if not value.keys() <= {'host','port','dbname','user','password','sslmode'}:
        return None
    host=value.get('host','')
    if value.get('dbname')!='private_drive_test' or value.get('port','5432')!='5432':
        return None
    remote=host in (RESOURCE,RESOURCE+'.frankfurt-postgres.render.com')
    local=(host=='127.0.0.1' and os.getenv('PD_CLOSED_TEST_LOCAL')=='YES'
           and os.getenv('PD_NATIVE_SMS_LIVE')=='NO')
    return (host,'5432','private_drive_test') if remote or local else None

def enabled(url):
    return bool(os.getenv('PD_CLOSED_TEST_ORDERS')=='YES' and target(url)
        and os.getenv('PD_NATIVE_SMS_ISOLATED')=='YES'
        and os.getenv('PD_DISPATCH_STAGING_ONLY')=='1'
        and os.getenv('PD_DISPATCH_PERSISTENT_QUEUE')=='1'
        and os.getenv('PD_NATIVE_PILOT_ASSIGNMENT')=='1'
        and os.getenv('PD_PAYMENT_MODE')=='disabled')

def configure(url):
    url=url.rstrip('\r\n')
    if not enabled(url):
        raise RuntimeError('Closed-test service and approved test database required')
    for key in ('PD_DISPATCH_ORDERS_DATABASE_URL','PD_PILOT_ASSIGNMENT_DATABASE_URL'):
        previous=os.getenv(key)
        if previous and target(previous)!=target(url):
            raise RuntimeError('Closed-test database aliases must refer to the same test database')
        # Reuse the service's existing private credential in process only.
        # No password is copied to Git, logs, API responses or the client.
        os.environ[key]=url
    return url
