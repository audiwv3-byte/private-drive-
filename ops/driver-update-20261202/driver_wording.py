"""Change display strings, preserving Python code structure and Latin protocol roles."""
import ast,copy,json,os,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
def convert(values,kind='literal'):
 if not values:return []
 process=subprocess.run([os.environ.get('PD_NODE','node'),str(HERE/'driver_wording.cjs')],input=json.dumps(dict(kind=kind,values=values),ensure_ascii=False),text=True,encoding='utf-8',capture_output=True,check=True)
 return json.loads(process.stdout)
def canonical(tree):
 tree=copy.deepcopy(tree)
 for node in ast.walk(tree):
  if isinstance(node,ast.Constant):node.kind=None
 return ast.dump(tree,include_attributes=False)
def python_source(source):
 tree=ast.parse(source);values=sorted({n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str)})
 mapping=dict(zip(values,convert(values)))
 class Replace(ast.NodeTransformer):
  def visit_Constant(self,node):
   if isinstance(node.value,str):node.value=mapping[node.value]
   return node
 changed=Replace().visit(copy.deepcopy(tree));parents={child:parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
 offsets=[0]
 for line in source.splitlines(keepends=True):offsets.append(offsets[-1]+len(line))
 def index(line,column):
  text=source.splitlines(keepends=True)[line-1]
  return offsets[line-1]+len(text.encode()[:column].decode())
 replacements=[]
 for node in ast.walk(tree):
  if not isinstance(node,(ast.Constant,ast.JoinedStr)):continue
  if isinstance(node,ast.Constant) and (not isinstance(node.value,str) or mapping[node.value]==node.value):continue
  parent=parents.get(node);inside=False
  while parent is not None:
   if isinstance(parent,ast.JoinedStr):inside=True;break
   parent=parents.get(parent)
  if inside:continue
  new=Replace().visit(copy.deepcopy(node))
  if canonical(node)==canonical(new):continue
  replacements.append((index(node.lineno,node.col_offset),index(node.end_lineno,node.end_col_offset),ast.unparse(new)))
 for start,end,value in sorted(replacements,reverse=True):source=source[:start]+value+source[end:]
 # Validate against the syntax accepted by the existing Python 3.10+ application.
 parsed=ast.parse(source,feature_version=(3,10))
 assert canonical(parsed)==canonical(changed),'Python structure changed beyond display constants'
 return source
def transform(source,suffix):
 if suffix=='.py':return python_source(source)
 return convert([source],{'.js':'javascript','.html':'html'}[suffix])[0]
