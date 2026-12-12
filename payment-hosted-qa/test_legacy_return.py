"""Public return compatibility; the handler must never access the order store."""
import unittest
from contextlib import contextmanager
from integrated_app import create_integrated

HOST='private-drive-mini-payment-qa-21im.onrender.com'
BASE='https://'+HOST

class LegacyReturn(unittest.TestCase):
    def setUp(self):
        @contextmanager
        def db():
            raise AssertionError('public return must never query or mutate an order')
            yield
        self.app=create_integrated(HOST,101,db,'sk_test_local_only','m'*48,'whsec_fixture_only',
                                   provider=object(),pricing=object())
        self.client=self.app.test_client()
    def get(self,path):
        return self.client.get(path,base_url=BASE,headers={'X-Forwarded-Proto':'https'})
    def test_existing_checkout_without_locator_opens_my_trips(self):
        for path in ('/payment-qa/?payment=return','/payment-qa/?payment=cancel',
                     '/payment-qa/return','/payment-qa/return?state=unknown&paid=true'):
            with self.subTest(path=path):
                r=self.get(path)
                self.assertEqual(r.status_code,200)
                self.assertIn('https://t.me/Privatdraivbot/paymentqa?startapp=trips',r.text)
                self.assertNotIn('QA Passenger',r.text)
    def test_owned_locator_is_only_a_locator(self):
        state='trip_'+'x'*32
        r=self.get('/payment-qa/return?state='+state+'&paid=true')
        self.assertEqual(r.status_code,200)
        self.assertIn('?startapp='+state,r.text)
        self.assertNotIn('Оплачено',r.text)
    def test_unknown_return_cannot_inject_an_external_destination(self):
        r=self.get('/payment-qa/return?state=https://untrusted.invalid')
        self.assertEqual(r.status_code,200)
        self.assertNotIn('untrusted.invalid',r.text)
        self.assertIn('?startapp=trips',r.text)

if __name__=='__main__':unittest.main(verbosity=2)
