"""Read-only aggregate display diagnostics. No source code or credentials are exported."""
import ast,json,re,sys,time
from pathlib import Path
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
print('DRIVER_DISPLAY_DIAGNOSTIC '+json.dumps(result,ensure_ascii=False,separators=(',',':')))
print('DRIVER_DIAGNOSTIC_COMPLETE hosting_writes=0 private_sources_exported=0 credential_reads=0')
