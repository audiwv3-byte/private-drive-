import base64, json, time
from urllib.parse import urlencode

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from pd_transfer_launch_qa import LaunchDenied, verified_tester
import pd_transfer_pg_qa as endpoint

BOT=9147496156
KEY=Ed25519PrivateKey.generate()
def signed(bot=BOT, uid=101, issued=None):
    fields={'auth_date':str(int(time.time()) if issued is None else issued), 'user':json.dumps({'id':uid})}
    payload=f"{bot}:WebAppData\n"+'\n'.join(f'{k}={v}' for k,v in sorted(fields.items()))
    return urlencode(dict(fields, signature=base64.urlsafe_b64encode(KEY.sign(payload.encode())).decode()))

def verify(raw):
    return verified_tester(raw,BOT,101,key=KEY.public_key().public_bytes_raw())

@pytest.mark.parametrize('raw,reason', [
 (None,'init_missing'),('user=%7B%7D','signature_missing'),(signed(bot=3),'signature_invalid'),
 (signed(uid=102),'tester_mismatch'),(signed(issued=int(time.time())-901),'auth_expired'),
 (signed()+'&user=bad','malformed')
])
def test_reason_keeps_exact_signature_and_identity_restrictions(raw,reason):
    with pytest.raises(LaunchDenied, match=f'^{reason}$'):
        verify(raw)

def test_exact_signature_still_accepted():
    assert verify(signed())==101

def test_response_has_only_fixed_diagnostics(monkeypatch,caplog):
    monkeypatch.setattr(endpoint,'read_config',lambda:('unused',None,101))
    monkeypatch.setattr(endpoint,'verified_tester',lambda raw,bot,tester:verify(raw))
    raw=signed(uid=102)
    r=endpoint.create_app().test_client().get('/qa/order',headers={'X-Telegram-Init-Data':raw})
    assert r.status_code==401 and r.json=={'error':'telegram_launch_required','reason':'tester_mismatch'}
    assert 'tester_mismatch' in caplog.text
    assert raw not in caplog.text and '102' not in caplog.text and raw not in r.text
