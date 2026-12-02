"""Install tested participant onboarding UI using existing authenticated server endpoints."""
import ast,hashlib,os,re,subprocess,sys,tempfile,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'prelaunch-20261109'))
from inspect_reset import HOST,PROJECT,session
import requests
HERE=Path(__file__).resolve().parent
assert os.environ.get('PD_UAT12_AUTHORISATION')=='PREPARE_1_DISPATCHER_3_DRIVERS_8_PASSENGERS'
VERSION='20261202-uat12-onboarding-v1';DOMAIN='/webapps/wilsonpark.pythonanywhere.com/';last=0.0
def api(method,path,**kwargs):
 global last
 if path.startswith('/files/path'):
  time.sleep(max(0,1.65-(time.monotonic()-last)));last=time.monotonic()
 response=session.request(method,HOST+path,timeout=kwargs.pop('timeout',40),**kwargs)
 assert response.status_code in (200,201,202,204),'Hosting request failed: HTTP '+str(response.status_code)
 return response
def get(name):return api('GET','/files/path'+PROJECT+name).content
def put(path,data):
 api('POST','/files/path'+path,files={'content':('content',data,'application/octet-stream')})
 assert api('GET','/files/path'+path).content==data,'Hosting readback mismatch'
def sha(data):return hashlib.sha256(data).hexdigest()
def reload_web():
 try:api('POST',DOMAIN+'reload/',timeout=(15,120))
 except requests.exceptions.ReadTimeout:print('UAT12_RELOAD_RESPONSE_DELAYED checking_readiness=true',flush=True)
meta=api('GET',DOMAIN).json();assert meta.get('enabled') is True and meta['source_directory'].rstrip('/')==PROJECT.rstrip('/')
original={name:get(name) for name in ('pd_registration.js','pd_tips_widget.py')}
assert sha(original['pd_registration.js'])=='aef1be8b53deb1ebc46f19da9eb55a51c6e10214792d8570f29d8b6af0e8678d','Expected verified driver-photo release is not installed'
source=original['pd_registration.js'].decode('utf-8-sig');marker='/* Existing Telegram applicants: own application, documents and assigned trips. */';assert source.count(marker)==1
script=source[:source.index(marker)]+(HERE/'cohort-cabinet.js').read_text(encoding='utf-8')
with tempfile.TemporaryDirectory() as directory:
 path=Path(directory)/'registration.js';path.write_text(script,encoding='utf-8');subprocess.run(['node','--check',str(path)],check=True)
widget=original['pd_tips_widget.py'].decode('utf-8-sig')
widget,count=re.subn(r'(/assets/pd-registration\.js\?v=)[^\s"\x27<>]+',lambda match:match[1]+VERSION,widget);assert count==1
ast.parse(widget)
planned={'pd_registration.js':script.encode(),'pd_tips_widget.py':widget.encode()}
run=os.environ['GITHUB_RUN_ID'];assert run.isdigit()
backup='/home/wilsonpark/private_drive_backups/uat12_frontend_20261202_'+run+'/'
for name,data in original.items():put(backup+name,data)
print('UAT12_BACKUP_VERIFIED files=2',flush=True)
changed=[]
try:
 for name in planned:assert get(name)==original[name],'Source changed since preflight'
 for name,data in planned.items():changed.append(name);put(PROJECT+name,data)
 reload_web();public=requests.Session();public.headers['Cache-Control']='no-cache';site='https://wilsonpark.pythonanywhere.com'
 for attempt in range(30):
  response=public.get(site+'/?_uat12='+VERSION+'&ready='+str(attempt),timeout=25)
  if response.status_code==200 and VERSION in response.text:break
  time.sleep(3)
 else:raise RuntimeError('Participant onboarding UI not confirmed')
 response=public.get(site+'/assets/pd-registration.js?v='+VERSION,timeout=25)
 assert response.status_code==200 and sha(response.content)==sha(planned['pd_registration.js'])
 assert all(text in response.text for text in ('pdOpenDriverRegistration','pdOpenDriverReview','pdDriverNewConsent','Кабинет водителя'))
 for endpoint in ('/api/me','/api/admin/driver-applications','/api/driver/work','/api/driver/documents/101/portrait'):
  assert public.get(site+endpoint,timeout=25).status_code==401,'Guest access boundary changed'
 for endpoint in ('/pilot-registration','/dispatch/login'):
  assert public.get(site+endpoint,timeout=25).status_code==200,'Existing entry page failed'
 print('UAT12_DEPLOY_VERIFIED release='+VERSION+' files=2 guest_guards=4 existing_pages=2 accounts_created=0 orders_created=0 payment_calls=0 bot_changes=0',flush=True)
except BaseException:
 for name in reversed(changed):put(PROJECT+name,original[name])
 reload_web();print('UAT12_ROLLBACK_VERIFIED original_sources_restored=true',flush=True);raise
