"""Regression tests for server-derived localities, with no external requests."""
import json
import unittest

from route_pricing import ExistingRoutePricing, RoadClient

VILNIUS = [25.2797, 54.6872]
KAUNAS = [23.9036, 54.8985]
TRAKAI = [24.934, 54.638]

class RoadFixture:
    def __init__(self):
        self.lookups = []
        self.unavailable = False

    def geocode(self, label):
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
        if point == VILNIUS:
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
        self.assertEqual(pin['cents'], 11000)  # Existing fixture tariff; not a production decision.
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
