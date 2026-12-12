"""Exercise the actual QA transport with a local mock; no external calls."""
import io
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from route_pricing import RoadClient, NoRedirect


class Transport(unittest.TestCase):
    @patch('route_pricing.build_opener')
    def test_geocode_uses_current_host(self, build):
        build.return_value.open.return_value = io.BytesIO(
            b'{"features":[{"geometry":{"coordinates":[25.28,54.68]}}]}'
        )
        self.assertEqual(RoadClient('fake-local-key').geocode('Vilnius 1'), [25.28, 54.68])
        request = build.return_value.open.call_args.args[0]
        self.assertEqual(request.get_method(), 'GET')
        self.assertEqual(urlsplit(request.full_url).netloc, 'api.heigit.org')
        self.assertEqual(urlsplit(request.full_url).path, '/pelias/v1/search')
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)['text'], ['Vilnius 1'])
        self.assertEqual(request.get_header('Authorization'), 'fake-local-key')
        self.assertIsInstance(build.call_args.args[0], NoRedirect)

    @patch('route_pricing.build_opener')
    def test_reused_directions_paths_are_mapped(self, build):
        for suffix in ('', '/geojson'):
            build.return_value.open.return_value = io.BytesIO(b'{}')
            body = b'{"coordinates":[[25,54],[24,54]]}'
            RoadClient('fake-local-key').ors_request(
                'https://api.openrouteservice.org/v2/directions/driving-car'+suffix, body
            )
            request = build.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url,
                'https://api.heigit.org/openrouteservice/v2/directions/driving-car'+suffix)
            self.assertEqual(request.get_method(), 'POST')
            self.assertEqual(request.data, body)

    @patch('route_pricing.build_opener')
    def test_does_not_send_key_to_unexpected_hosts_or_paths(self, build):
        for url in ('http://api.heigit.org/pelias/v1/search',
                    'https://api.heigit.org@else.test/pelias/v1/search',
                    'https://api.heigit.org/other'):
            with self.assertRaisesRegex(ValueError, 'routing_host'):
                RoadClient('fake-local-key').ors_request(url)
        build.assert_not_called()

    @patch('route_pricing.build_opener')
    def test_missing_key_fails_before_network(self, build):
        with self.assertRaisesRegex(RuntimeError, 'qa_routing_not_configured'):
            RoadClient('').geocode('Vilnius')
        build.assert_not_called()


if __name__ == '__main__':
    unittest.main()
