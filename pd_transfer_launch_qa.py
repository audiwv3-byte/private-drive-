"""Verify Telegram initData for one configured test bot and tester."""
import base64
import json
import re
import time
from urllib.parse import parse_qsl
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature

# Telegram's public key for the normal Telegram network, where Transfer runs.
TELEGRAM_MAIN_KEY = bytes.fromhex('e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d')

class LaunchDenied(Exception):
    """Fixed diagnostic only; never carry init data, an ID, or a token."""
    def __init__(self, reason="malformed"):
        self.reason=reason
        super().__init__(reason)

def verified_tester(raw,bot_id,tester_id,*,now=time.time,key=TELEGRAM_MAIN_KEY):
    if type(bot_id) is not int or bot_id<=0 or type(tester_id) is not int or tester_id<=0:
        raise LaunchDenied("config")
    if raw is None or raw=="":
        raise LaunchDenied("init_missing")
    if not isinstance(raw,str) or len(raw)>8192:
        raise LaunchDenied("malformed")
    try:
        pairs=parse_qsl(raw,strict_parsing=True,keep_blank_values=True,max_num_fields=25,errors='strict')
        fields=dict(pairs)
        if len(fields)!=len(pairs) or any(not re.fullmatch(r'[a-z_][a-z0-9_]{0,47}',k) or '\n' in v or '\r' in v for k,v in pairs):
            raise LaunchDenied("malformed")
        signature=fields.pop('signature',None)
        fields.pop('hash',None)
        if not signature: raise LaunchDenied("signature_missing")
        if not re.fullmatch(r'[A-Za-z0-9_-]{86}(?:==)?',signature):
            raise LaunchDenied("signature_invalid")
        signed=str(bot_id)+':WebAppData\n'+'\n'.join(f'{k}={v}' for k,v in sorted(fields.items()))
        sig=base64.b64decode(signature.rstrip('=')+'==',altchars=b'-_',validate=True)
        Ed25519PublicKey.from_public_bytes(key).verify(sig,signed.encode())
        auth=fields['auth_date']
        if not re.fullmatch(r'\d{1,12}',auth): raise LaunchDenied("malformed")
        if not -30<=now()-int(auth)<=900: raise LaunchDenied("auth_expired")
        uid=json.loads(fields['user'])['id']
        if type(uid) is not int or uid<1: raise LaunchDenied("malformed")
        if uid!=tester_id: raise LaunchDenied("tester_mismatch")
        return uid
    except InvalidSignature:
        raise LaunchDenied("signature_invalid") from None
    except (ValueError,TypeError,KeyError):
        raise LaunchDenied("malformed") from None
