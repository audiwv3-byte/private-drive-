"""Focused QA map-selection contracts, no cloud writes or real identity fixtures."""
import io,time,unittest
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
from integrated_app import create_integrated
from route_pricing import ExistingRoutePricing,RoadClient
from pd_transfer_launch_qa import LaunchDenied

HOST='private-drive-mini-payment-qa-21im.onrender.com'
BASE='https://'+HOST
class Road:
    def __init__(self):self.points=[];self.fail=False
    def geocode(self,*a):raise AssertionError('not used for reverse')
    def ors_request(self,*a):raise AssertionError('not used for reverse')
    def reverse(self,point):
        if self.fail:raise OSError('fixture routing down')
        self.points.append(point);return dict(available=True,label='Public station, Vilnius, Lithuania')

class MapReverse(unittest.TestCase):
    def setUp(self):
        self.road=Road();self.pricing=ExistingRoutePricing(road=self.road)
        @contextmanager
        def db():raise AssertionError('map reverse must not access the order DB');yield
        def verify(raw,bot,tester):
            if raw!='fixture-valid':raise LaunchDenied('invalid')
            return 101
        self.app=create_integrated(HOST,101,db,'sk_test_local_only','m'*48,'whsec_fixture_only',
            verify=verify,provider=object(),pricing=self.pricing)
        self.app.testing=True;self.client=self.app.test_client()
        self.headers={'X-Forwarded-Proto':'https','Origin':BASE,'X-Telegram-Init-Data':'fixture-valid'}
    def send(self,data,headers=None):
        return self.client.post('/api/map/reverse',json=data,base_url=BASE,headers=self.headers if headers is None else headers)
    def test_authenticated_map_point_reaches_same_qa_transport(self):
        r=self.send({'point_coordinates':[25.2849,54.6702]})
        self.assertEqual(r.status_code,200);self.assertEqual(r.json['label'],'Public station, Vilnius, Lithuania')
        self.assertEqual(self.road.points,[[25.2849,54.6702]])
    def test_missing_and_invalid_auth_fail_before_provider(self):
        for proof in ('','wrong'):
            r=self.send({'point_coordinates':[25,54]},self.headers|{'X-Telegram-Init-Data':proof})
            self.assertEqual(r.status_code,401)
        self.assertEqual(self.road.points,[])
    def test_cross_origin_is_rejected(self):
        self.assertEqual(self.send({'point_coordinates':[25,54]},self.headers|{'Origin':'https://else.invalid'}).status_code,403)
    def test_invalid_coordinates_and_extra_fields_fail_before_provider(self):
        for data in ({},[],{'point_coordinates':[True,54]},{'point_coordinates':[25,float('nan')]},
                     {'point_coordinates':[181,54]},{'point_coordinates':[25,91]},
                     {'point_coordinates':[25,54],'price':110}):
            self.assertEqual(self.send(data).status_code,400,str(data))
        self.assertFalse(self.road.points)
    def test_outage_is_visible_and_creates_no_order_or_price(self):
        self.road.fail=True;r=self.send({'point_coordinates':[25,54]})
        self.assertEqual(r.status_code,503);self.assertEqual(r.json['error_code'],'map_reverse_unavailable')
        self.assertNotIn('price',r.json)
    @patch('route_pricing.build_opener')
    def test_real_transport_keeps_qa_key_in_header_and_uses_allowed_reverse_path(self,build):
        build.return_value.open.return_value=io.BytesIO(b'{"features":[{"properties":{"label":"Public station"}}]}')
        self.assertEqual(RoadClient('fake-local-key').reverse([25.2849,54.6702]),{'label':'Public station','available':True})
        req=build.return_value.open.call_args.args[0];u=urlsplit(req.full_url)
        self.assertEqual((u.netloc,u.path),('api.heigit.org','/pelias/v1/reverse'))
        self.assertNotIn('fake-local-key',req.full_url)
        self.assertEqual(req.get_header('Authorization'),'fake-local-key')
        self.assertEqual(parse_qs(u.query)['point.lon'],['25.2849'])

if __name__=='__main__':unittest.main(verbosity=2)
