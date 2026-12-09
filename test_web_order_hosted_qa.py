from base64 import urlsafe_b64encode
from pathlib import Path
import json
import os
import time
from uuid import uuid4
from urllib.parse import parse_qs,urlencode,urlsplit
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import psycopg
from werkzeug.test import Client
from werkzeug.wrappers import Response
import pd_web_order_hosted_qa as web
from pd_transfer_launch_qa import verified_tester

def test_postgres_browser_handoff(monkeypatch):
    base=os.environ["PD_WEB_LOCAL_DSN"]
    url=urlsplit(base)
    assert (url.hostname,url.username,url.password,url.path)==("127.0.0.1","postgres","synthetic-only","/private_drive_test")
    marker=uuid4()
    with psycopg.connect(base,autocommit=True) as db:
        db.execute("CREATE TABLE public.native_auth_users (id text PRIMARY KEY)")
        db.execute(Path('migrations/native_dispatch_orders.sql').read_text())
        boot=Path(os.environ['PD_WEB_QA_BOOTSTRAP']).read_text().replace("\\set ON_ERROR_STOP on\n","").replace(" AS marker_set \\gset",";").replace(":'instance_id'",repr(str(marker)))
        db.execute(boot)
        db.execute("ALTER ROLE transfer_qa_runtime LOGIN PASSWORD 'synthetic-only'")
    qa=f"host=127.0.0.1 port={url.port} user=transfer_qa_runtime dbname=private_drive_test password=synthetic-only sslmode=disable"
    monkeypatch.setattr(web,'read_config',lambda:(qa,marker,101))
    key=Ed25519PrivateKey.generate()
    monkeypatch.setattr(web,'verified_tester',lambda raw,bot,tester:verified_tester(raw,bot,tester,key=key.public_key().public_bytes_raw()))
    def proof(ch,uid=101):
        f={'auth_date':str(int(time.time())),'start_param':ch,'user':json.dumps({'id':uid})}
        msg=f"{web.BOT_ID}:WebAppData\n"+"\n".join(f"{k}={v}" for k,v in sorted(f.items()))
        return urlencode(dict(f,signature=urlsafe_b64encode(key.sign(msg.encode())).decode().rstrip('=')))
    from pd_transfer_hosted_qa_wsgi import application
    c=Client(application,Response);t=Client(application,Response)
    assert c.get('/website-qa/order-map.html',base_url='https://invalid.example').status_code==404
    assert c.get('/website-qa/order-map.html',base_url='http://'+web.HOST).status_code==404
    def req(client,path,body=None,origin=web.ORIGIN):
        return client.open('/website-qa/'+path,method='POST' if body is not None else 'GET',base_url=web.ORIGIN,json=body,headers={'Origin':origin})
    assert req(c,'order-map.html').status_code==200
    assert req(c,'queue').status_code==401
    order={'request_id':str(uuid4())}
    assert req(c,'order',order).status_code==401
    assert req(c,'challenge',{},'https://invalid.example').status_code==403
    response=req(c,'challenge',{})
    assert {'secure','httponly','samesite=strict'}<=set(x.strip().lower() for x in response.headers['Set-Cookie'].split(';'))
    ch=response.json['challenge']
    cb=t.get('/?tgWebAppStartParam='+ch,base_url=web.ORIGIN)
    assert b'/website-qa/telegram.js' in cb.data
    assert req(t,'transfer-confirm',{'init_data':proof(ch,uid=999)}).status_code==403
    assert req(t,'transfer-confirm',{'init_data':proof(ch+'x')}).status_code==403
    assert req(t,'transfer-confirm',{'init_data':proof(ch)}).status_code==200
    assert req(t,'transfer-confirm',{'init_data':proof(ch)}).status_code==403
    assert req(t,'queue').status_code==401
    assert req(c,'session').json=={'authorized':True}
    out=req(c,'order',order)
    assert out.status_code==200
    assert out.json['total_cents']==400 and out.json['paid'] is False
    oid=out.json['order_id']
    assert req(c,'order',order).json['order_id']==oid
    assert oid.encode() in req(c,'queue').data
    with psycopg.connect(base) as db:
        assert db.execute("SELECT id::text,source,booking_details->>'payment_mode' FROM public.pd_dispatch_orders").fetchall()==[(oid,'web','disabled')]
