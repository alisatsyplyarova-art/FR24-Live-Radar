import json
from pathlib import Path
import struct
import tempfile
import unittest

from fr24_collector.network.areas import RadarArea
from fr24_collector.network.har_template import (
    HarTemplateError, LIVEFEED_URL, build_area_request_body, load_livefeed_template,
)


def sample_template():
    data = bytearray(70)
    data[:7] = bytes((0, 0, 0, 0, 65, 10, 20))
    for offset, tag in zip((7, 12, 17, 22), (13, 21, 29, 37)):
        data[offset] = tag
    return bytes(data)


class HarTemplateTests(unittest.TestCase):
    def test_loader_filters_sensitive_headers(self):
        har = {"log": {"entries": [{
            "request": {
                "url": LIVEFEED_URL,
                "method": "POST",
                "postData": {"text": sample_template().decode("latin1")},
                "headers": [
                    {"name": "Content-Type", "value": "application/grpc-web+proto"},
                    {"name": "Cookie", "value": "secret"},
                    {"name": "Authorization", "value": "secret"},
                ],
            }
        }]}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.har"
            path.write_text(json.dumps(har), encoding="utf-8")
            body, headers = load_livefeed_template(path)
        self.assertEqual(body, sample_template())
        self.assertEqual(len(headers), 1)
        self.assertIn("Content-Type", headers)

    def test_area_builder_updates_four_float_fields(self):
        area = RadarArea("home", "Home", 40, 50, 100)
        body = build_area_request_body(sample_template(), area)
        values = [struct.unpack_from("<f", body, offset)[0] for offset in (8, 13, 18, 23)]
        self.assertGreater(values[0], 40)
        self.assertLess(values[1], 40)
        self.assertLess(values[2], 50)
        self.assertGreater(values[3], 50)

    def test_antimeridian_crossing_is_rejected(self):
        area = RadarArea("edge", "Edge", 0, 179.9, 100)
        with self.assertRaises(HarTemplateError):
            build_area_request_body(sample_template(), area)

    def test_unknown_template_layout_is_rejected(self):
        with self.assertRaises(HarTemplateError):
            build_area_request_body(b"bad", RadarArea("a", "A", 0, 0, 100))


if __name__ == "__main__":
    unittest.main()
