"""Install exactly two public JS fixes plus their cache versions; never accesses databases."""
import ast,hashlib,json,os,re,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'prelaunch-20261109'))
from inspect_reset import HOST,PROJECT,session
import requests
from jinja2 import Environment
ROOT=Path(__file__).resolve().parent
DOMAIN='/webapps/wilsonpark.pythonanywhere.com/'
VERSION='20261202-pilot-account-v1'
last=0.0
def call(method,path,**kwargs):
 global last
 if path.startswith('/files/path'):
  time.sleep(max(0,1.65-(time.monotonic()-last)));last=time.monotonic()
 response=session.request(method,HOST+path,timeout=40,**kwargs)
 assert response.status_code in (200,201,202,204),'Hosting operation failed: HTTP '+str(response.status_code)
 return response
def get(path):return call('GET','/files/path'+path).content
def put(path,data):
 call('POST','/files/path'+path,files={'content':('content',data,'application/octet-stream')})
 assert get(path)==data,'Hosting readback mismatch'
def sha(data):return hashlib.sha256(data).hexdigest()
assert os.environ.get('PD_FIX_MODE') in ('preflight','apply')
mode=os.environ['PD_FIX_MODE']
if mode=='apply':assert os.environ.get('PD_FIX_AUTHORISATION')=='INSTALL_CABINET_AND_NOTICE_FIX_20261202'
metadata=call('GET',DOMAIN).json()
assert metadata.get('enabled') is True and metadata['source_directory'].rstrip('/')==PROJECT.rstrip('/'),'Unexpected web application'
manifest=json.loads((ROOT/'release/manifest.json').read_text())
assert {item['file'] for item in manifest}=={'pd_registration.js','pd_passenger_notices.js'}
original={};planned={}
for item in manifest:
 name=item['file'];original[name]=get(PROJECT+name)
 assert sha(original[name])==item['before_sha256'],'Server file changed since audit: '+name
 payload=(ROOT/'release'/name).read_bytes()
 assert sha(payload)==item['after_sha256'],'Release hash mismatch'
 planned[name]=payload
cache_updates=0
for name in ('miniapp/templates/index.html','pd_tips_widget.py'):
 original[name]=get(PROJECT+name)
 source=original[name].decode('utf-8-sig')
 for asset in ('pd-registration.js','pd-passenger-notices-v5.js'):
  source,count=re.subn(r'(/assets/'+re.escape(asset)+r'\?v=)[^\s"\x27<>]+',lambda match:match[1]+VERSION,source)
  cache_updates+=count
 if name.endswith('.py'):ast.parse(source)
 else:Environment().parse(source)
 if source.encode()!=original[name]:planned[name]=source.encode()
assert cache_updates==2,'Unexpected asset cache anchors'
print('PREFLIGHT_OK files='+str(len(planned))+' database_access=0 console_commands=0 bot_changes=0')
if mode=='preflight':sys.exit(0)
run=os.environ['GITHUB_RUN_ID'];assert run.isdigit()
backup='/home/wilsonpark/private_drive_backups/fixes_20261202_'+run+'/'
for name in planned:put(backup+name,original[name])
put(backup+'manifest.json',json.dumps({name:sha(original[name]) for name in planned},sort_keys=True).encode())
print('BACKUP_VERIFIED files='+str(len(planned)))
changed=[]
try:
 # Lease check immediately before the first production write.
 for name in planned:assert get(PROJECT+name)==original[name],'Server changed after preflight'
 for name,data in planned.items():
  changed.append(name);put(PROJECT+name,data)
 call('POST',DOMAIN+'reload/')
 public=requests.Session();site='https://wilsonpark.pythonanywhere.com'
 for attempt in range(10):
  page=public.get(site+'/?_pd_release='+VERSION,timeout=25)
  if page.status_code==200 and page.text.count(VERSION)>=2:break
  time.sleep(3)
 else:raise RuntimeError('Updated page not confirmed')
 for item in manifest:
  response=public.get(site+item['public_path']+'?v='+VERSION,timeout=25)
  assert response.status_code==200 and sha(response.content)==item['after_sha256'],'Public asset mismatch'
 for endpoint in ('/api/me','/api/driver/work','/api/admin/orders','/api/driver/documents/101/license_front'):
  response=public.get(site+endpoint,timeout=25)
  assert response.status_code==401,'Guest access boundary changed'
 for endpoint in ('/pilot-registration','/dispatch/login','/privacy','/driver-privacy'):
  assert public.get(site+endpoint,timeout=25).status_code==200,'Existing entry page failed'
 print('DEPLOY_VERIFIED release='+VERSION+' files='+str(len(planned))+' guest_guards=4 existing_pages=4 database_access=0 bot_changes=0')
except BaseException:
 for name in reversed(changed):put(PROJECT+name,original[name])
 call('POST',DOMAIN+'reload/')
 print('ROLLBACK_VERIFIED original_files_restored=true')
 raise
