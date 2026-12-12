"""Run the existing server calculator without importing its bot/DB/credentials.

Only named pure functions and tariff defaults are compiled from the checked-in
owning sources. Imports, decorators and module-level initialization never run.
Road routing requires a separate QA ORS credential; no public demo fallback.
"""
import ast, hashlib, json, logging, math, os, re, ssl
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPSHandler
import certifi
from flask import Flask, g, request, jsonify

ROOT=Path(__file__).resolve().parent.parent
TARIFFS=('BASE_FARE','RATE_KM','RATE_MIN','MIN_FARE','ROUNDTRIP_FACTOR','DEMAND_MULTIPLIER','EMPTY_RETURN_FACTOR')
# Passenger terminal, Rodunios kelias 2 (contractor terminal project map, not runway ARP).
# Keep the named quick-pick route and its tariff tied to the same public landmark.
VNO_TERMINAL='Vilnius Airport (VNO)'
VNO_TERMINAL_POINT=(25.280294,54.642700)
VNO_MATCH_METRES=250
FIELDS=('ride_service','origin','destination','origin_coordinates','destination_coordinates','stop_address','roundtrip','extras')

def distance_metres(first,second):
    lon1,lat1=map(math.radians,first)
    lon2,lat2=map(math.radians,second)
    dlat=lat2-lat1;dlon=lon2-lon1
    half=math.sin(dlat/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    return 12742000*math.asin(math.sqrt(max(0,min(1,half))))

def route_input(data):
    if not isinstance(data,dict):raise ValueError('invalid_route')
    out={k:data[k] for k in FIELDS if k in data}
    out.update(ride_service=out.get('ride_service','transfer'),roundtrip=out.get('roundtrip',False),
               extras=out.get('extras',[]),stop_address=out.get('stop_address',''))
    if out['ride_service'] not in ('taxi','transfer'):raise ValueError('invalid_service')
    if data.get('stops'):raise ValueError('use_stop_address')
    return out

def route_hash(data):
    return hashlib.sha256(json.dumps(route_input(data),sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def _functions(filename,names,namespace):
    tree=ast.parse((ROOT/filename).read_text(encoding='utf-8'))
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
    if {n.name for n in nodes}!=set(names):raise RuntimeError('pricing_source_changed')
    for n in nodes:n.decorator_list=[]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),filename,'exec'),namespace)
    return tree

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class RoadClient:
    def __init__(self,key):self.key=key
    def ors_request(self,url,body=None):
        if not self.key:raise RuntimeError('qa_routing_not_configured')
        u=urlsplit(url)
        # Reused server helpers still pass legacy URLs. Map known paths
        # locally; never connect to the old host or follow a redirect.
        legacy = {
            '/geocode/search': '/pelias/v1/search',
            '/geocode/reverse': '/pelias/v1/reverse',
            '/v2/directions/driving-car': '/openrouteservice/v2/directions/driving-car',
            '/v2/directions/driving-car/geojson': '/openrouteservice/v2/directions/driving-car/geojson',
        }
        path = legacy.get(u.path) if u.netloc == 'api.openrouteservice.org' else u.path
        if (u.scheme != 'https' or u.fragment or
            u.netloc not in ('api.openrouteservice.org', 'api.heigit.org') or
            path not in legacy.values()):
            raise ValueError('routing_host')
        url = urlunsplit(('https', 'api.heigit.org', path, u.query, ''))
        headers={'Authorization':self.key,'Content-Type':'application/json','User-Agent':'PRIVATE-DRIVE-isolated-QA'}
        opener=build_opener(NoRedirect(),HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
        with opener.open(Request(url,data=body,headers=headers),timeout=8) as response:
            raw=response.read(400001)
        if len(raw)>400000:raise ValueError('routing_size')
        return json.loads(raw)
    def geocode(self,address):
        m=re.fullmatch(r'\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*',address)
        if m:
            lat,lon=map(float,m.groups())
            if -90<=lat<=90 and -180<=lon<=180:return [lon,lat]
            raise ValueError('coordinates')
        doc=self.ors_request('https://api.heigit.org/pelias/v1/search?'+urlencode({'text':address,'size':1}))
        return doc['features'][0]['geometry']['coordinates']

    def locality(self, point):
        lon, lat = point
        query = urlencode({'point.lon': lon, 'point.lat': lat, 'size': 1})
        doc = self.ors_request('https://api.heigit.org/pelias/v1/reverse?' + query)
        features = doc['features']
        if not features:
            raise RuntimeError('qa_route_locality_unavailable')
        props = features[0]['properties']
        country = props.get('country_a')
        if not isinstance(country, str) or not country:
            raise RuntimeError('qa_route_locality_unavailable')
        if country.upper() != 'LTU':
            return ''
        locality = props.get('locality')
        if not locality and props.get('layer') == 'locality':
            locality = props.get('name')
        return locality if isinstance(locality, str) else ''

    def reverse(self, point):
        # A display label only. Pricing still uses the selected coordinates and
        # server-derived localities; a label never decides the fare.
        lon, lat = point
        query = urlencode({'point.lon': lon, 'point.lat': lat, 'size': 1, 'layers': 'address,street'})
        doc = self.ors_request('https://api.heigit.org/pelias/v1/reverse?' + query)
        features = doc.get('features') or []
        label = str((features[0].get('properties') or {}).get('label') or '').strip()[:200] if features else ''
        return dict(label=label or ('Точка на карте (%.5f, %.5f)' % (lat, lon)), available=bool(label))

class ExistingRoutePricing:
    def __init__(self,*,road=None):
        shared=dict(Decimal=Decimal,ROUND_HALF_UP=ROUND_HALF_UP,math=math,json=json,re=re)
        core_ns=dict(shared)
        tree=_functions('Euro_Baltic_Transfer.py',('quote','euro','duration_display'),core_ns)
        # Use the existing source defaults, with QA-only optional overrides.
        overrides=json.loads(os.getenv('PD_QA_PRICING_TARIFFS_JSON','{}'))
        if not isinstance(overrides,dict) or set(overrides)-set(TARIFFS):raise RuntimeError('invalid_qa_tariffs')
        # This default is owned by the isolated Mini App; shared/production defaults are untouched.
        overrides.setdefault('MIN_FARE','0')
        for n in tree.body:
            if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in TARIFFS:
                name=n.targets[0].id
                if not isinstance(n.value,ast.Call) or getattr(n.value.func,'id','')!='config_decimal':raise RuntimeError('pricing_source_changed')
                value=Decimal(str(overrides.get(name,ast.literal_eval(n.value.args[1]))))
                if not value.is_finite() or not 0<=value<=10000:raise RuntimeError('invalid_qa_tariffs')
                core_ns[name]=value
        if not set(TARIFFS)<=core_ns.keys():raise RuntimeError('pricing_source_changed')
        transport=road or RoadClient(os.getenv('PD_STAGING_ORS_API_KEY',''))
        self._transport=transport
        def geocode(address):
            # Explicit map coordinates have already replaced the display label.
            if address.strip().casefold()==VNO_TERMINAL.casefold():
                return list(VNO_TERMINAL_POINT)
            return transport.geocode(address)
        core=SimpleNamespace(quote=core_ns['quote'],duration_display=core_ns['duration_display'],
            geocode=geocode,ors_request=transport.ors_request,LOG=logging.getLogger('qa-route'))
        points_ns=dict(shared);_functions('pd_map_points.py',('read_point','route_address'),points_ns)
        self._read_point=points_ns['read_point']
        stops_ns=dict(shared);_functions('pd_stops.py',('address','directions'),stops_ns)
        fixed_ns=dict(shared,unicodedata=__import__('unicodedata'));_functions('pd_fixed_prices.py',('city','base'),fixed_ns)
        def directions(*args):
            feature, start, end = stops_ns['directions'](*args)
            g.qa_rate_endpoints = (start, end)
            return feature, start, end

        def fixed_base(data):
            if data.get('stop_address') or not hasattr(g, 'qa_rate_endpoints'):
                return None
            start, end = g.qa_rate_endpoints
            del g.qa_rate_endpoints  # Do not retry locality lookups in the legacy error handler.
            direct_transfer=data['ride_service']=='transfer' and not data.get('roundtrip')
            if direct_transfer:
                at_start=distance_metres(start,VNO_TERMINAL_POINT)<=VNO_MATCH_METRES
                at_end=distance_metres(end,VNO_TERMINAL_POINT)<=VNO_MATCH_METRES
                if at_start!=at_end:
                    # The airport's own reverse geocode may say Naujininkai or have no locality.
                    # Only the city-side endpoint needs that provider's Vilnius locality.
                    if fixed_ns['city'](transport.locality(end if at_start else start))=='vilnius':
                        return '40.00'
            origin=transport.locality(start)
            destination=transport.locality(end)
            if direct_transfer and (fixed_ns['city'](origin),fixed_ns['city'](destination))==('vilnius','kaunas'):
                return '120.00'
            return fixed_ns['base'](dict(data,origin=origin,destination=destination))

        ns=dict(shared,request=request,jsonify=jsonify,auth=lambda:None,core=core,
            pd_map_points=SimpleNamespace(**points_ns),
            pd_stops=SimpleNamespace(address=stops_ns['address'],directions=directions),
            pd_fixed_prices=SimpleNamespace(base=fixed_base))
        _functions('miniapp_server.py',('pd_pet_extras','validate_route_data','pd_pet_price','miniapp_service_type',
            'sober_driver_price','with_sober_extra','route'),ns)
        self._route=ns['route'];self._validate=ns['validate_route_data'];self.app=Flask('existing-qa-calculator')
    def reverse(self, data):
        if not isinstance(data,dict) or set(data)!={'point_coordinates'}:raise ValueError('invalid_map_point')
        point=self._read_point(data,'point')
        if point is None:raise ValueError('invalid_map_point')
        return self._transport.reverse(point)

    def calculate(self,data):
        payload=route_input(data);self._validate(payload)
        with self.app.test_request_context('/api/route',method='POST',json=payload):
            result=self._route().get_json()
        # The old endpoint can offer a label-based fixed price on a routing
        # outage. This integration deliberately requires a real road result.
        if not result.get('available') or not result.get('road_coordinates') or result.get('price_only'):
            raise RuntimeError('route_quote_unavailable')
        amount=Decimal(str(result.get('price','')))
        if not amount.is_finite() or amount<=0 or amount!=amount.quantize(Decimal('.01')) or amount>1000000:
            raise RuntimeError('invalid_server_quote')
        return dict(result,cents=int(amount*100),currency='eur',quote_source='existing_server_calculator')
