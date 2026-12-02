"""Owner-approved read-only cabinet audit. Private results are encrypted locally.

No application modules are imported, no login is attempted, no application writes,
console input, payment calls, or messages are performed. Only GET is used on the
hosting API; SQLite copies are opened read-only in an ephemeral runner directory.
"""
import ast
import base64
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
import sys
import tempfile
import time
import urllib.parse

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'prelaunch-20261109'))
from inspect_reset import HOST, PROJECT, session, encrypt

last_file_request=0.0
def read_api(path,optional=False):
    global last_file_request
    if path.startswith('/files/path'):
        time.sleep(max(0,1.65-(time.monotonic()-last_file_request)))
        last_file_request=time.monotonic()
    response=session.get(HOST+path,timeout=35)
    if optional and response.status_code==404:
        return None
    if response.status_code!=200:
        raise RuntimeError('Read-only hosting request failed: HTTP '+str(response.status_code))
    return response

def imported_modules(tree):
    names=set()
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):
            names.update(item.name for item in node.names if item.name.startswith('pd_'))
        elif isinstance(node,ast.ImportFrom) and node.module and node.module.startswith('pd_'):
            names.add(node.module)
    return names

def static_path(node,known):
    """Resolve literal pathlib expressions without executing hosting code."""
    if isinstance(node,ast.Constant) and isinstance(node.value,str):return PurePosixPath(node.value)
    if isinstance(node,ast.Name):return known.get(node.id)
    if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Div):
        left=static_path(node.left,known);right=static_path(node.right,known)
        return left/right if left is not None and right is not None else None
    if isinstance(node,ast.Call):
        if isinstance(node.func,ast.Name) and node.func.id=='Path' and len(node.args)==1:return static_path(node.args[0],known)
        if isinstance(node.func,ast.Attribute) and node.func.attr=='home' and isinstance(node.func.value,ast.Name) and node.func.value.id=='Path':return PurePosixPath('/home/wilsonpark')
    return None

def source_summary(source):
    tree=ast.parse(source)
    paths=[];db_names=set();auth_functions=[];db_expressions={}
    for node in ast.walk(tree):
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr in ('route','get','post','put','patch','delete') and node.args and isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str) and node.args[0].value.startswith('/'):
            paths.append(node.args[0].value)
        if isinstance(node,ast.Constant) and isinstance(node.value,str) and re.fullmatch(r'[A-Za-z_0-9][A-Za-z_0-9.-]*\.(?:db|sqlite|sqlite3)',node.value):
            db_names.add(node.value)
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and re.search(r'auth|login|require|role|profile|document|driver|pilot|session',node.name,re.I):
            auth_functions.append(node.name)
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name) and re.search(r'(?:^|_)(?:DB|DATABASE)(?:$|_)',target.id):
                    expression=ast.get_source_segment(source,node.value)
                    if expression and len(expression)<400:db_expressions[target.id]=expression
    functions=[dict(name=node.name,characters=len(ast.get_source_segment(source,node) or '')) for node in tree.body if isinstance(node,(ast.FunctionDef,ast.ClassDef))]
    return dict(routes=sorted(set(paths)),database_names=sorted(db_names),access_and_profile_functions=sorted(set(auth_functions)),database_expressions=db_expressions,imports=sorted(imported_modules(tree)),top_level_definitions=functions),db_names,tree

def main():
    result={'checked_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'hosting_writes':0,'login_attempts':0,'payment_calls':0}
    response=read_api('/files/path'+PROJECT+'miniapp_server.py')
    server=response.content.decode('utf-8-sig')
    sources={'miniapp_server.py':server}
    # PythonAnywhere's domain WSGI file can mount a separate cabinet application.
    wsgi_path='/var/www/wilsonpark_pythonanywhere_com_wsgi.py'
    wsgi=read_api('/files/path'+wsgi_path,optional=True)
    wsgi_text=wsgi.content.decode('utf-8-sig') if wsgi is not None else ''
    if wsgi_text:
        sources['hosting_wsgi.py']=wsgi_text
        result['private_wsgi_source']=wsgi_text if len(wsgi_text)<10000 else 'TOO_LARGE'
    extra_directories=set()
    if wsgi_text:
        wsgi_tree=ast.parse(wsgi_text);known={}
        for node in wsgi_tree.body:
            if isinstance(node,ast.Assign):
                value=static_path(node.value,known)
                if value is not None:
                    for target in node.targets:
                        if isinstance(target,ast.Name):known[target.id]=value
        release=known.get('_pd_release')
        owner_state=known.get('_pd_config')
        if release is not None and release.is_relative_to('/home/wilsonpark'):
            listing=read_api('/files/tree/?'+urllib.parse.urlencode({'path':str(release)})).json()
            py_paths=[]
            for item in listing:
                path=PurePosixPath(str(item))
                if path.is_relative_to(release) and path.suffix=='.py' and not any(re.search(r'cache|venv|test',part,re.I) for part in path.relative_to(release).parts):py_paths.append(path)
            result['dedicated_release_source_paths']=[str(path) for path in sorted(py_paths)]
            available={path.stem:path for path in py_paths if path.parent==release}
            queue=['pd_dispatcher_production_wsgi'];visited=set()
            while queue and len(visited)<24:
                name=queue.pop(0)
                if name in visited or name not in available:continue
                visited.add(name);path=available[name]
                response=read_api('/files/path'+str(path));body=response.content.decode('utf-8-sig')
                sources['cabinet_release/'+str(path.relative_to(release))]=body
                children=imported_modules(ast.parse(body))
                preferred=['pd_web_dispatcher','pd_dispatch_accounts','pd_dispatch_persistent','pd_pilot_qa_intake','pd_pilot_admin_approval','pd_dispatcher_staging_wsgi']
                queue.extend([child for child in preferred if child in children and child not in visited])
                queue.extend(sorted(children-set(preferred)-visited))
            result['cabinet_dependency_inventory_truncated']=bool(queue)
        if owner_state is not None and owner_state.is_relative_to('/home/wilsonpark'):
            extra_directories.add(owner_state)
            # Read only a data-directory setting, never password, token or MFA files.
            for node in ast.walk(wsgi_tree):
                if not isinstance(node,ast.Dict):continue
                for key,value in zip(node.keys,node.values):
                    if not(isinstance(key,ast.Constant) and key.value in ('DATA_DIR','DATA_PATH','DB_PATH','DATABASE_PATH') and isinstance(value,ast.Constant) and isinstance(value.value,str)):continue
                    setting=read_api('/files/path'+str(owner_state/value.value),optional=True)
                    if setting is not None:
                        candidate=PurePosixPath(setting.text.strip())
                        if candidate.is_absolute() and candidate.is_relative_to('/home/wilsonpark'):
                            extra_directories.add(candidate.parent if candidate.suffix in ('.db','.sqlite','.sqlite3') else candidate)
    result['cabinet_data_directories']=[str(path) for path in sorted(extra_directories)]
    inventory=read_api('/files/tree/?'+urllib.parse.urlencode({'path':PROJECT})).json()
    assert isinstance(inventory,list)
    source_paths=[]
    for item in inventory:
        path=PurePosixPath(str(item))
        if path.parent==PurePosixPath(PROJECT) and path.suffix=='.py' and re.search(r'dispatch|portal|cabinet|driver|pilot|web',path.name,re.I):source_paths.append(str(path))
    result['cabinet_source_files_in_project']=sorted(source_paths)
    for path in sorted(source_paths)[:14]:
        response=read_api('/files/path'+path)
        sources[PurePosixPath(path).name]=response.content.decode('utf-8-sig')
    result['wsgi_referenced_paths']=sorted({node.value for node in ast.walk(ast.parse(wsgi_text)) if isinstance(node,ast.Constant) and isinstance(node.value,str) and node.value.startswith('/home/wilsonpark/') and len(node.value)<300}) if wsgi_text else []
    selected=set()
    pending=imported_modules(ast.parse(server))
    for _ in range(2):
        names=sorted(name for name in pending-selected if re.fullmatch(r'pd_[A-Za-z_0-9]+',name) and re.search(r'dispatch|portal|web|cabinet|paypal|paysend|telegram|role',name))
        if not names:break
        for name in names:
            selected.add(name)
            response=read_api('/files/path'+PROJECT+name+'.py',optional=True)
            if response is not None:
                source=response.content.decode('utf-8-sig')
                sources[name+'.py']=source
                pending.update(imported_modules(ast.parse(source)))
    result['source_inventory']={}
    referenced_db_names=set()
    snippets={};snippet_budget=18000
    for filename,source in sources.items():
        summary,names,tree=source_summary(source)
        summary['sha256']=hashlib.sha256(source.encode()).hexdigest()
        result['source_inventory'][filename]=summary
        referenced_db_names.update(names)
        if filename=='miniapp_server.py':continue
        for node in ast.walk(tree):
            if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) or not re.search(r'auth|login|required|require_|profile|document|pilot|driver|mount_dispatcher|create_app',node.name,re.I):continue
            text=ast.get_source_segment(source,node)
            if not text or len(text)>4000 or len(text)>snippet_budget:continue
            # Do not transmit possible hard-coded credentials even inside ciphertext.
            if re.search(r'(?:sk_live_|sk_test_|whsec_|[0-9]{6,12}:[A-Za-z0-9_-]{20,})',text):continue
            snippets[filename+':'+node.name]=text
            snippet_budget-=len(text)
    result['private_function_excerpts']=snippets
    listing=inventory
    assert isinstance(listing,list),'Unexpected file inventory shape'
    result['file_inventory_may_be_truncated']=len(listing)>=1000
    candidates=[]
    base=PurePosixPath(PROJECT)
    for item in listing:
        path=PurePosixPath(str(item))
        if not path.is_relative_to(base) or path.name in ('users.db','orders.db') or path.name not in referenced_db_names:continue
        relative=path.relative_to(base)
        if any(re.search(r'backup|snapshot|venv|cache',part,re.I) for part in relative.parts):continue
        candidates.append(str(path))
    for directory in sorted(extra_directories):
        other_listing=read_api('/files/tree/?'+urllib.parse.urlencode({'path':str(directory)})).json()
        if not isinstance(other_listing,list):continue
        for item in other_listing:
            path=PurePosixPath(str(item))
            if path.is_relative_to(directory) and path.suffix in ('.db','.sqlite','.sqlite3') and not any(re.search(r'backup|snapshot|cache',part,re.I) for part in path.relative_to(directory).parts):
                candidates.append(str(path))
    result['additional_databases']={}
    with tempfile.TemporaryDirectory(prefix='pd-cabinet-readonly-') as folder:
        for index,path in enumerate(sorted(set(candidates))):
            detail={}
            wal=read_api('/files/path'+path+'-wal',optional=True)
            if wal is not None and wal.content:
                detail['not_read_reason']='active_WAL_requires_consistent_snapshot'
                result['additional_databases'][path]=detail;continue
            response=read_api('/files/path'+path)
            content=response.content
            if not content.startswith(b'SQLite format 3\x00'):
                detail['not_read_reason']='not_SQLite';result['additional_databases'][path]=detail;continue
            if read_api('/files/path'+path).content!=content:
                detail['not_read_reason']='database_changed_during_read';result['additional_databases'][path]=detail;continue
            local=Path(folder)/(str(index)+'.db');local.write_bytes(content)
            connection=sqlite3.connect(local.as_uri()+'?mode=ro',uri=True)
            try:
                connection.execute('PRAGMA query_only=ON')
                detail['integrity_ok']=connection.execute('PRAGMA quick_check').fetchone()[0]=='ok'
                detail['tables']={}
                tables=[row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence'")]
                for table in tables:
                    if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',table):continue
                    columns=[row[1] for row in connection.execute('PRAGMA table_info('+table+')')]
                    counts={'count':connection.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],'columns':columns}
                    if 'role' in columns:
                        roles={}
                        for role,count in connection.execute('SELECT role,COUNT(*) FROM '+table+' GROUP BY role'):
                            key=role if role in ('admin','dispatcher','driver','pilot','passenger') else 'other'
                            roles[key]=roles.get(key,0)+count
                        counts['role_counts']=roles
                    detail['tables'][table]=counts
            finally:connection.close()
            result['additional_databases'][path]=detail
    result['unlocated_referenced_database_names']=sorted(referenced_db_names-{'users.db','orders.db'}-{PurePosixPath(path).name for path in candidates})
    # Current onboarding is needed only for local, synthetic profile/document tests.
    onboarding=read_api('/files/path'+PROJECT+'pd_onboarding.py').content.decode('utf-8-sig')
    ast.parse(onboarding)
    result['private_onboarding_source']=onboarding
    result['onboarding_sha256']=hashlib.sha256(onboarding.encode()).hexdigest()
    compressed=base64.b64encode(gzip.compress(json.dumps(result,ensure_ascii=False).encode(),mtime=0)).decode()
    encrypt({'payload_encoding':'gzip+base64','payload':compressed})
    print('EXTENDED_READONLY_DONE hosting_writes=0 login_attempts=0 payment_calls=0 private_results_encrypted=true')

if __name__=='__main__':main()
