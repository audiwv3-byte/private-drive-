from driver_wording import python_source
source='''ROLE = "pilot"
DATA = {"pilots": []}
SQL = "SELECT * FROM accounts WHERE role='pilot'"
def note(name):
    return f"Пилот назначен: {name}"
'''
changed=python_source(source);scope={};exec(changed,scope)
assert scope['ROLE']=='pilot'
assert 'pilots' in scope['DATA']
assert scope['SQL'].endswith("role='pilot'")
assert scope['note']('A')=='Водитель назначен: A'
print('PASS Python constants, f-strings, SQL and protocol roles')
