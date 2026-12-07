import io
import json
import unittest
from app import DriverQa, PHONE

class Tests(unittest.TestCase):
    def setUp(self):
        self.time = 100
        salt=bytes(32)
        self.app=DriverQa(salt.hex(),DriverQa.digest_code(salt,"735381"),1000,now=lambda:self.time)
    def call(self, method,path,body=None,token=""):
        raw=json.dumps(body).encode() if body is not None else b""
        env={"REQUEST_METHOD":method,"PATH_INFO":path,"CONTENT_LENGTH":str(len(raw)),
             "wsgi.input":io.BytesIO(raw),"HTTP_AUTHORIZATION":"Bearer "+token}
        response=[]
        result=self.app(env,lambda status,headers:response.append(status))
        return int(response[0].split()[0]), json.loads(b"".join(result))
    def request_code(self):
        status,body=self.call("POST","/native-auth/request-code",{"channel":"phone","destination":PHONE})
        self.assertEqual(status,200)
        self.assertFalse(body["sms_sent"])
        return body["challenge_id"]
    def verify(self,challenge,code="735381"):
        return self.call("POST","/native-auth/verify-code",{"challenge_id":challenge,"code":code})
    def test_driver_login_session_cabin_and_signout(self):
        challenge=self.request_code()
        status,login=self.verify(challenge)
        self.assertEqual((status,login["role"],login["token_type"]),(200,"pilot","Bearer"))
        token=login["access_token"]
        self.assertEqual(self.call("POST","/native-auth/session",token=token)[1]["role"],"pilot")
        self.assertEqual(self.call("GET","/native-identity/status",token=token)[1]["status"],"approved")
        self.assertEqual(self.call("GET","/native-pilot-availability",token=token)[1]["online"],False)
        self.assertEqual(self.call("GET","/native-pilot-orders",token=token)[1]["orders"],[])
        self.assertEqual(self.call("POST","/native-auth/sign-out",token=token)[0],200)
        self.assertEqual(self.call("POST","/native-auth/session",token=token)[0],401)
    def test_wrong_code_consumes_challenge_and_enrollment_is_one_use(self):
        challenge=self.request_code()
        self.assertEqual(self.verify(challenge,"123456")[0],401)
        self.assertEqual(self.verify(challenge)[0],401)
        self.assertEqual(self.verify(self.request_code())[0],200)
        self.assertEqual(self.verify(challenge)[0],429)
    def test_expired_challenge(self):
        challenge=self.request_code()
        self.time=405
        self.assertEqual(self.verify(challenge)[0],401)
    def test_expired_enrollment(self):
        self.time=1001
        self.assertEqual(self.call("POST","/native-auth/request-code",{"channel":"phone","destination":PHONE})[0],429)
    def test_real_number_is_never_used(self):
        self.assertEqual(self.call("POST","/native-auth/request-code",{"channel":"phone","destination":"+37060000000"})[0],400)
    def test_unauthenticated_cabin(self):
        for path in ("/native-identity/status","/native-pilot-orders","/native-pilot-availability"):
            self.assertEqual(self.call("GET",path)[0],401)
    def test_expired_session(self):
        token=self.verify(self.request_code())[1]["access_token"]
        self.time=3701
        self.assertEqual(self.call("POST","/native-auth/session",token=token)[0],401)
    def test_no_write_routes_or_integrations(self):
        self.assertEqual(self.call("GET","/health")[1], {"status":"ok","qa":"remote-driver-only","sms_enabled":False,"payments_enabled":False,"orders_enabled":False})
        for method,path in (("PATCH","/native-pilot-availability"),("POST","/native-identity/submit"),("POST","/native-orders")):
            self.assertEqual(self.call(method,path)[0],404)
