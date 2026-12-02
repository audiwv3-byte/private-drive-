"""Read-only aggregate display diagnostics. No source code or credentials are exported."""
import ast,json,re,sys,time,urllib.parse
from pathlib import Path,PurePosixPath
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'prelaunch-20261109'))
from inspect_reset import HOST,PROJECT,session
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'driver-update-20261202'))
from driver_wording import transform
result={};last=0.0
def read(path):
 global last
 time.sleep(max(0,1.65-(time.monotonic()-last)));last=time.monotonic()
 response=session.get(HOST+'/files/path'+path,timeout=40)
 assert response.status_code==200,'Read-only source request failed'
 return response.content.decode('utf-8-sig')
for name in ('miniapp/templates/index.html','miniapp_server.py','pd_languages.py','pd_tips_widget.py','pd_photo_review.py'):
 source=read(PROJECT+name);after=transform(source,Path(name).suffix)
 detail={'changed':source!=after,'raw_ru_before':len(re.findall('пилот',source,re.I)),'raw_ru_after':len(re.findall('пилот',after,re.I))}
 if name.endswith('.html'):
  visible=re.sub(r'<script\b[^>]*>[\s\S]*?</script>|<style\b[^>]*>[\s\S]*?</style>','',after,flags=re.I)
  detail['visible_ru_after']=len(re.findall('пилот',visible,re.I))
 else:
  tree=ast.parse(source)
  detail['template_names']=sorted({node.value for node in ast.walk(tree) if isinstance(node,ast.Constant) and isinstance(node.value,str) and re.fullmatch(r'[A-Za-z0-9_./-]+\.html',node.value)})
  detail['local_import_names']=sorted({node.module for node in ast.walk(tree) if isinstance(node,ast.ImportFrom) and node.module and (node.module.startswith('pd_') or node.module=='flask')})
 result[name]=detail
wsgi=ast.parse(read('/var/www/wilsonpark_pythonanywhere_com_wsgi.py'));release=None
for node in ast.walk(wsgi):
 if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='_pd_release' for target in node.targets):
  if isinstance(node.value,ast.Constant):release=node.value.value
  elif isinstance(node.value,ast.Call) and node.value.args and isinstance(node.value.args[0],ast.Constant):release=node.value.args[0].value
assert isinstance(release,str) and release.startswith('/home/wilsonpark/pd-pilot-release-')
response=session.get(HOST+'/files/tree/?'+urllib.parse.urlencode({'path':release}),timeout=40);assert response.status_code==200
html_paths=[str(value) for value in response.json() if PurePosixPath(str(value)).suffix=='.html' and PurePosixPath(str(value)).is_relative_to(PurePosixPath(release))]
result['web_html_files']=[str(PurePosixPath(path).relative_to(PurePosixPath(release))) for path in html_paths]
source=read(release+'/pd_pilot_qa_intake.py')
result['web_registration_template_names']=sorted({node.value for node in ast.walk(ast.parse(source)) if isinstance(node,ast.Constant) and isinstance(node.value,str) and re.fullmatch(r'[A-Za-z0-9_./-]+\.html',node.value)})
for path in html_paths[:12]:
 source=read(path);after=transform(source,'.html')
 result['web-template/'+PurePosixPath(path).name]={'raw_ru_before':len(re.findall('пилот',source,re.I)),'raw_ru_after':len(re.findall('пилот',after,re.I)),'changed':source!=after}
print('DRIVER_DISPLAY_DIAGNOSTIC '+json.dumps(result,ensure_ascii=False,separators=(',',':')))
print('DRIVER_DIAGNOSTIC_COMPLETE hosting_writes=0 private_sources_exported=0 credential_reads=0')
