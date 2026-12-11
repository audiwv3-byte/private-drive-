"""New server signature gate checks; not a Telegram WebView acceptance test."""
import sys,unittest,json,base64,time
from pathlib import Path
from urllib.parse import urlencode
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from pd_transfer_launch_qa import verified_tester,LaunchDenied

class SignatureGate(unittest.TestCase):
    def setUp(self):
        self.key=Ed25519PrivateKey.generate();self.pub=self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        self.bot=9147496156;self.tester=101;self.now=int(time.time())
    def proof(self,**changes):
        d={'auth_date':str(self.now),'user':json.dumps({'id':self.tester}),'query_id':'qa-signature-unit-only'}|changes
        data=str(self.bot)+':WebAppData\n'+'\n'.join(k+'='+v for k,v in sorted(d.items()))
        return urlencode(d|{'signature':base64.urlsafe_b64encode(self.key.sign(data.encode())).decode().rstrip('=')})
    def test_test_key_is_never_accepted_by_real_server_default(self):
        with self.assertRaises(LaunchDenied):verified_tester(self.proof(),self.bot,self.tester)
    def test_signature_covers_bot_identity_and_body(self):
        proof=self.proof()
        self.assertEqual(verified_tester(proof,self.bot,self.tester,now=lambda:self.now,key=self.pub),self.tester)
        for raw,bot in ((proof,self.bot+1),(proof+'&user=x',self.bot),(proof.replace('qa-signature-unit-only','changed'),self.bot)):
            with self.assertRaises(LaunchDenied):verified_tester(raw,bot,self.tester,now=lambda:self.now,key=self.pub)
    def test_signed_stale_future_and_other_tester_are_denied(self):
        for changes in ({'auth_date':str(self.now-901)},{'auth_date':str(self.now+31)},{'user':json.dumps({'id':102})}):
            with self.assertRaises(LaunchDenied):verified_tester(self.proof(**changes),self.bot,self.tester,now=lambda:self.now,key=self.pub)
    def test_unsigned_notebook_hmac_and_empty_proof_are_denied(self):
        for raw in ('','fixture only',urlencode({'auth_date':self.now,'user':'{"id":101}','hash':'a'*64})):
            with self.assertRaises(LaunchDenied):verified_tester(raw,self.bot,self.tester)

if __name__=='__main__':unittest.main(verbosity=2)
