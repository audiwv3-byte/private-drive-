"""Regression: a delayed reload response must proceed to public readiness checks."""
import ast
from pathlib import Path
from types import SimpleNamespace
class ReadTimeout(Exception):pass
requests=SimpleNamespace(exceptions=SimpleNamespace(ReadTimeout=ReadTimeout))
tree=ast.parse(Path(__file__).with_name('deploy_driver_update.py').read_text(encoding='utf-8'))
function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='reload_web')
calls=[]
def delayed(*args,**kwargs):
 calls.append((args,kwargs));raise requests.exceptions.ReadTimeout('synthetic delayed response')
scope={'call':delayed,'requests':requests,'DOMAIN':'/synthetic-webapp/'}
exec(compile(ast.Module(body=[function],type_ignores=[]),'<reload regression>','exec'),scope)
scope['reload_web']()
assert len(calls)==1 and calls[0][1]['timeout']==(15,120)
def failed(*args,**kwargs):raise RuntimeError('synthetic HTTP failure')
scope['call']=failed
try:scope['reload_web']()
except RuntimeError:pass
else:raise AssertionError('An actual reload failure was ignored')
print('PASS delayed reload response continues to readiness verification; actual error still fails')
