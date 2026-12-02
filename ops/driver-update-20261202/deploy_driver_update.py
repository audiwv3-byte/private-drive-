"""Owner-authorized display wording and identity-photo update; no database or payment calls."""
import ast,base64,hashlib,json,os,re,sys,time,urllib.parse
from pathlib import Path,PurePosixPath
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'prelaunch-20261109'))
from inspect_reset import HOST,PROJECT,session
from driver_wording import transform
import requests
HERE=Path(__file__).resolve().parent
MODE=os.environ.get('PD_DRIVER_MODE');assert MODE in ('preflight','apply')
if MODE=='apply':assert os.environ.get('PD_DRIVER_AUTHORISATION')=='DRIVER_WORDING_AND_PERSONAL_PHOTO_20261202'
VERSION='20261202-driver-photo-v4'
DOMAIN='/webapps/wilsonpark.pythonanywhere.com/'
last=0.0
def call(method,path,**kwargs):
 global last
 if path.startswith('/files/path'):
  time.sleep(max(0,1.65-(time.monotonic()-last)));last=time.monotonic()
 response=session.request(method,HOST+path,timeout=kwargs.pop('timeout',40),**kwargs)
 assert response.status_code in (200,201,202,204),'Hosting request failed: HTTP '+str(response.status_code)
 return response
def get(path):return call('GET','/files/path'+path).content
def put(path,data):
 call('POST','/files/path'+path,files={'content':('content',data,'application/octet-stream')})
 assert get(path)==data,'Hosting readback mismatch'
def sha(data):return hashlib.sha256(data).hexdigest()
def reload_web():
 try:call('POST',DOMAIN+'reload/',timeout=(15,120))
 except requests.exceptions.ReadTimeout:print('RELOAD_RESPONSE_DELAYED checking_public_readiness=true',flush=True)
run=os.environ['GITHUB_RUN_ID'];assert run.isdigit()
meta=call('GET',DOMAIN).json();assert meta.get('enabled') is True and meta['source_directory'].rstrip('/')==PROJECT.rstrip('/')
cache=Path(os.environ['RUNNER_TEMP'])/'pd-driver-verified-plan.json'
if MODE=='apply':
 saved=json.loads(cache.read_text())
 assert saved['run']==run and saved['commit']==os.environ['GITHUB_SHA'] and saved['version']==VERSION
 original={key:base64.b64decode(value) for key,value in saved['original'].items()}
 planned={key:base64.b64decode(value) for key,value in saved['planned'].items()}
 wsgi=saved['wsgi']
 print('VERIFIED_EPHEMERAL_PLAN_LOADED files='+str(len(planned)),flush=True)
else:
 # Only this application's own source files and templates are considered.
 inventory=call('GET','/files/tree/?'+urllib.parse.urlencode({'path':PROJECT})).json()
 for folder in ('miniapp/templates/','miniapp/static/'):
  inventory.extend(call('GET','/files/tree/?'+urllib.parse.urlencode({'path':PROJECT+folder})).json())
 base=PurePosixPath(PROJECT);candidates=set()
 for value in inventory:
  path=PurePosixPath(str(value))
  if not path.is_relative_to(base):continue
  relative=path.relative_to(base)
  if re.search(r'(?:[._-](?:before|backup|bak|old)(?:[._-]|$))',path.name,re.I):continue
  if path.parent==base and path.suffix in ('.py','.js') and not re.search(r'^(?:test|audit|backup|reset|deploy|check|inspect|verify|apply|prepare|preview)[_-]',path.name,re.I):candidates.add(str(path))
  elif relative.parts[:2]==('miniapp','templates') and path.suffix=='.html':candidates.add(str(path))
  elif relative.parts[:2]==('miniapp','static') and path.suffix=='.js' and path.name.startswith(('pd_','pd-')):candidates.add(str(path))
 assert len(candidates)<200,'Unexpected application source inventory'
 # Verify the actual mounted web-cabinet release before changing its display labels.
 wsgi=get('/var/www/wilsonpark_pythonanywhere_com_wsgi.py').decode('utf-8-sig')
 tree=ast.parse(wsgi);release=None
 for node in ast.walk(tree):
  if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='_pd_release' for target in node.targets):
   if isinstance(node.value,ast.Constant) and isinstance(node.value.value,str):release=node.value.value
   elif isinstance(node.value,ast.Call) and node.value.args and isinstance(node.value.args[0],ast.Constant):release=node.value.args[0].value
 assert isinstance(release,str) and release.startswith('/home/wilsonpark/pd-pilot-release-'),'Mounted cabinet source changed'
 release_root=PurePosixPath(release)
 web_inventory=call('GET','/files/tree/?'+urllib.parse.urlencode({'path':release})).json()
 for value in web_inventory:
  path=PurePosixPath(str(value))
  if path.parent==release_root and path.name in {'pd_dispatcher_production_wsgi.py','pd_web_dispatcher.py','pd_pilot_qa_intake.py','pd_dispatch_accounts.py','pd_dispatch_persistent.py','pd_live_pilot_map.py','pd_site_analytics.py','pd_unified_accounts_schema.py','pd_pilot_registration.html','pd_dispatcher_dashboard.html','pd_dispatcher_mapbox.html'}:candidates.add(str(path))
 original={};planned={};counts=[]
 for number,path in enumerate(sorted(candidates),1):
  data=get(path);source=data.decode('utf-8-sig')
  if path==PROJECT+'pd_registration.js':
   assert sha(data)=='047fad1f1a1384b35011030cd9dbeba0bc4d5f7997e93c21ac4805d3fa2e6e8d','Cabinet changed since approved baseline'
   marker='/* Existing Telegram applicants: own application, documents and assigned trips. */'
   assert source.count(marker)==1
   source=source[:source.index(marker)]+(HERE/'pilot-cabinet.js').read_text(encoding='utf-8')
  if re.search(r'пилот|pilot|Pilot',source,re.I):
   try:source=transform(source,PurePosixPath(path).suffix)
   except Exception as error:raise RuntimeError('Display source transformation failed: '+PurePosixPath(path).name+' ('+type(error).__name__+')') from None
  # Refresh local script versions so the phone receives the new labels and identity card.
  if path==PROJECT+'miniapp/templates/index.html':
   source=re.sub(r'(/assets/[A-Za-z0-9_.-]+\.js)(?:\?v=[^\s"\x27<>]+)?',lambda match:match[1]+'?v='+VERSION,source)
  if path==PROJECT+'pd_tips_widget.py':
   source=re.sub(r'(/assets/[A-Za-z0-9_.-]+\.js\?v=)[^\s"\x27<>]+',lambda match:match[1]+VERSION,source)
   ast.parse(source)
  after=source.encode()
  if after!=data:
   original[path]=data;planned[path]=after
   counts.append(dict(file=str(PurePosixPath(path).relative_to(base)) if PurePosixPath(path).is_relative_to(base) else 'web-cabinet/'+PurePosixPath(path).name,before=sha(data),after=sha(after)))
  if number%15==0:print('SOURCE_PROGRESS checked='+str(number)+' of='+str(len(candidates)),flush=True)
 assert PROJECT+'pd_registration.js' in planned and PROJECT+'miniapp/templates/index.html' in planned
 print('DRIVER_PREFLIGHT_OK source_files='+str(len(candidates))+' changed_files='+str(len(planned))+' database_access=0 bot_restart=0',flush=True)
 print('DISPLAY_CHANGE_MANIFEST '+json.dumps(counts,separators=(',',':')),flush=True)
 saved=dict(run=run,commit=os.environ['GITHUB_SHA'],version=VERSION,wsgi=wsgi,
  original={key:base64.b64encode(value).decode() for key,value in original.items()},
  planned={key:base64.b64encode(value).decode() for key,value in planned.items()})
 with os.fdopen(os.open(cache,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as stream:json.dump(saved,stream)
if MODE=='preflight':sys.exit(0)
backup='/home/wilsonpark/private_drive_backups/driver_photo_20261202_'+run+'/'
for index,(path,data) in enumerate(original.items()):put(backup+str(index)+'.source',data)
put(backup+'manifest.json',json.dumps([dict(original=path,backup=str(index)+'.source',sha256=sha(data)) for index,(path,data) in enumerate(original.items())],indent=2).encode())
print('DRIVER_BACKUP_VERIFIED files='+str(len(planned)),flush=True)
changed=[]
try:
 assert get('/var/www/wilsonpark_pythonanywhere_com_wsgi.py').decode('utf-8-sig')==wsgi,'Hosting mount changed'
 for path in planned:assert get(path)==original[path],'Source changed since preflight'
 for path,data in planned.items():
  changed.append(path);put(path,data)
 reload_web()
 public=requests.Session();site='https://wilsonpark.pythonanywhere.com'
 public.headers['Cache-Control']='no-cache'
 for attempt in range(30):
  response=public.get(site+'/?_pd_driver='+VERSION+'&ready='+str(attempt),timeout=25)
  if response.status_code==200 and VERSION in response.text:break
  time.sleep(3)
 else:raise RuntimeError('Updated site not confirmed')
 for endpoint in ('/','/pilot-registration','/dispatch/login','/privacy','/driver-privacy'):
  response=public.get(site+endpoint,timeout=25);assert response.status_code==200,'Public entry page unavailable'
  assert not re.search(r'(?<![А-Яа-я])пилот(?:а|у|ом|е|ы|ов|ам|ами|ах)?(?![А-Яа-я])',re.sub(r'<script\b[^>]*>[\s\S]*?</script>|<style\b[^>]*>[\s\S]*?</style>','',response.text,flags=re.I),re.I),'Old visible Russian display term remains: '+endpoint
 response=public.get(site+'/assets/pd-registration.js?v='+VERSION,timeout=25)
 assert response.status_code==200 and sha(response.content)==sha(planned[PROJECT+'pd_registration.js']),'Cabinet asset mismatch'
 assert 'Кабинет водителя' in response.text and 'pd-pilot-identity-photo' in response.text
 for endpoint in ('/api/me','/api/driver/work','/api/admin/orders','/api/driver/documents/101/portrait'):
  assert public.get(site+endpoint,timeout=25).status_code==401,'Guest access changed'
 print('DRIVER_DEPLOY_VERIFIED release='+VERSION+' files='+str(len(planned))+' public_pages=5 guest_guards=4 database_access=0 payment_calls=0 bot_restart=0',flush=True)
except BaseException:
 for path in reversed(changed):put(path,original[path])
 reload_web();print('DRIVER_ROLLBACK_VERIFIED original_sources_restored=true',flush=True);raise
