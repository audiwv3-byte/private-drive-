"""Regression tests for server-derived localities, with no external requests."""
import json
import unittest

from route_pricing import ExistingRoutePricing, RoadClient, VNO_TERMINAL, VNO_TERMINAL_POINT

VILNIUS = [25.2797, 54.6872]
KAUNAS = [23.9036, 54.8985]
TRAKAI = [24.934, 54.638]
VNO = list(VNO_TERMINAL_POINT)
OUTSIDE_VNO = [25.2805, 54.6505]

class RoadFixture:
    def __init__(self):
        self.lookups = []
        self.unavailable = False

    def geocode(self, label):
        if label==VNO_TERMINAL:
            return VNO
        if label == 'Vilnius station':
            return VILNIUS
        if label == 'Kaunas station':
            return KAUNAS
        if label == 'Intermediate stop':
            return TRAKAI
        lat, lon = map(float, label.split(','))
        return [lon, lat]

    def ors_request(self, url, body):
        return {'features': [{'properties': {'summary': {'distance': 102000, 'duration': 4500}},
                              'geometry': {'coordinates': json.loads(body)['coordinates']}}]}

    def locality(self, point):
        self.lookups.append(point)
        if self.unavailable:
            raise OSError('fixture locality unavailable')
        if point==VNO:
            return 'Naujininkai'
        if point in (VILNIUS,OUTSIDE_VNO):
            return 'Vilnius'
        if point == KAUNAS:
            return 'Kaunas'
        return 'Trakai'

class LocalityPricing(unittest.TestCase):
    def setUp(self):
        self.road = RoadFixture()
        self.pricing = ExistingRoutePricing(road=self.road)
        self.addresses = dict(origin='Vilnius station', destination='Kaunas station')
        self.pins = dict(origin='Map point one', destination='Map point two',
                         origin_coordinates=VILNIUS, destination_coordinates=KAUNAS)

    def test_address_and_pins_share_distance_geometry_and_price(self):
        address = self.pricing.calculate(self.addresses)
        pin = self.pricing.calculate(self.pins)
        for key in ('km', 'minutes', 'road_coordinates', 'base_price', 'cents'):
            self.assertEqual(address[key], pin[key], key)
        self.assertEqual(pin['cents'], 12000)
        self.assertEqual(self.road.lookups, [VILNIUS, KAUNAS] * 2)

    def test_misleading_label_does_not_get_fixed_price(self):
        quote = self.pricing.calculate(dict(self.pins, destination='Kaunas', destination_coordinates=TRAKAI))
        self.assertEqual(quote['base_price'], '99.80')
        self.assertEqual(quote['cents'], 9980)

    def test_roundtrip_unchanged_and_stop_bypasses_fixed_price(self):
        self.assertEqual(self.pricing.calculate(dict(self.pins, roundtrip=True))['cents'], 20000)
        self.road.lookups.clear()
        quote = self.pricing.calculate(dict(self.pins, stop_address='Intermediate stop'))
        self.assertEqual(quote['base_price'], '99.80')
        self.assertEqual(self.road.lookups, [])

    def test_lookup_failure_does_not_quote_fallback(self):
        self.road.unavailable = True
        with self.assertLogs('qa-route', level='ERROR'):
            with self.assertRaisesRegex(RuntimeError, 'route_quote_unavailable'):
                self.pricing.calculate(self.pins)
        self.assertEqual(self.road.lookups, [VILNIUS])

    def test_airport_transfer_same_fare_from_address_and_pins_both_directions(self):
        def calculate(origin,destination,**extra):
            return self.pricing.calculate(dict(origin=origin,destination=destination,**extra))['cents']
        self.assertEqual(calculate('Vilnius station',VNO_TERMINAL),4000)
        self.assertEqual(calculate(VNO_TERMINAL,'Vilnius station'),4000)
        self.assertEqual(calculate('Point A','Point B',origin_coordinates=VILNIUS,destination_coordinates=VNO),4000)
        self.assertEqual(calculate('Point B','Point A',origin_coordinates=VNO,destination_coordinates=VILNIUS),4000)

    def test_airport_fare_does_not_apply_to_taxi_stops_roundtrip_or_false_labels(self):
        route=dict(self.pins,destination=VNO_TERMINAL,destination_coordinates=VNO)
        for override in ({'ride_service':'taxi'},{'stop_address':'Intermediate stop'},
                         {'roundtrip':True},{'destination_coordinates':OUTSIDE_VNO},
                         {'destination_coordinates':TRAKAI},
                         {'origin_coordinates':VNO}):
            with self.subTest(override=override):
                self.assertNotEqual(self.pricing.calculate(dict(route,**override))['cents'],4000)

    def test_canonical_airport_is_routed_to_terminal_even_if_provider_search_would_miss(self):
        standard=self.road.geocode
        self.road.geocode=lambda label:TRAKAI if label==VNO_TERMINAL else standard(label)
        out=self.pricing.calculate(dict(origin='Vilnius station',destination=VNO_TERMINAL))
        self.assertEqual(out['road_coordinates'][-1],VNO)
        self.assertEqual(out['cents'],4000)

    def test_airport_fare_requires_other_point_to_be_in_vilnius(self):
        quote=self.pricing.calculate(dict(origin='Point A',destination='Point B',
           origin_coordinates=TRAKAI,destination_coordinates=VNO))
        self.assertNotEqual(quote['cents'],4000)

    def test_reverse_transport_uses_provider_locality_without_address_label(self):
        road = RoadClient('fixture')
        seen = []
        def call(url):
            seen.append(url)
            return {'features': [{'properties': {'country_a': 'LTU', 'locality': 'Kaunas',
                                                   'label': 'Untrusted display label'}}]}
        road.ors_request = call
        self.assertEqual(road.locality(KAUNAS), 'Kaunas')
        self.assertEqual(seen, ['https://api.heigit.org/pelias/v1/reverse?point.lon=23.9036&point.lat=54.8985&size=1'])
