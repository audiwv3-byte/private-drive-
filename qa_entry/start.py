"""Bootstrap failure output is fixed; no credentials reach logs or process argv."""
import os,sys
from bootstrap_db import provision
from config import config

try:provision()
except Exception as exc:
    print('ENTRY_QA_BOOTSTRAP_BLOCKED '+type(exc).__name__,file=sys.stderr)
    raise SystemExit(1)
runtime=config()['runtime']
os.environ['PD_ENTRY_RUNTIME_DSN']=runtime
os.environ.pop('PD_ENTRY_BOOTSTRAP_DATABASE_URL',None)
port=os.environ.get('PORT','10000')
if not port.isdecimal() or not 1024<int(port)<65536:raise SystemExit('invalid_port')
os.execvp('gunicorn',['gunicorn','--chdir','qa_entry','--workers','1','--threads','2','--bind','0.0.0.0:'+port,'--error-logfile','-','--access-logfile','/dev/null','server:application'])
