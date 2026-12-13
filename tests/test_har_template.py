import base64
import json
from pathlib import Path
import struct
import tempfile
import unittest

from protobuf_parser import collect_fields, encode_varint, iter_fields
from fr24_collector.network.areas import RadarArea
from fr24_collector.network.har_template import (
    HarTemplateError, LIVEFEED_URL, build_area_request_body, load_livefeed_template,
)


def length_field(number, payload):
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def fixed32_field(number, value):
    return encode_varint((number << 3) | 5) + struct.pack("<f", value)


def sample_template():
    bounds = b"".join(fixed32_field(number, value) for number, value in (
        (1, 50.0), (2, 30.0), (3, 40.0), (4, 60.0),
    ))
    settings = length_field(1, b"settings-keep")
    field_mask = length_field(1, b"old")
    unknown = encode_varint(99 << 3) + encode_varint(12345)
    payload = (
        length_field(1, bounds)
        + length_field(2, settings)
        + length_field(10, field_mask)
        + unknown
    )
    return bytes([0]) + len(payload).to_bytes(4, "big") + payload


def unpack_request(body):
    payload = body[5:]
    top = collect_fields(payload)
    bounds_payload = top[1][0].raw_value
    bounds = collect_fields(bounds_payload)
    values = {
        number: struct.unpack("<f", bounds[number][0].raw_value)[0]
        for number in (1, 2, 3, 4)
    }
    mask_payload = top[10][0].raw_value
    mask = [
        item.raw_value.decode("utf-8")
        for item in iter_fields(mask_payload)
        if item.number == 1 and item.wire_type == 2
    ]
    return payload, top, values, mask


class HarTemplateTests(unittest.TestCase):
    def test_loader_filters_sensitive_headers(self):
        template = sample_template()
        har = {"log": {"entries": [{
            "request": {
                "url": LIVEFEED_URL,
                "method": "POST",
                "postData": {"text": template.decode("latin1")},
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
        self.assertEqual(body, template)
        self.assertEqual(len(headers), 1)
        self.assertIn("Content-Type", headers)

    def test_loader_supports_base64_har_body(self):
        template = sample_template()
        har = {"log": {"entries": [{
            "request": {
                "url": LIVEFEED_URL,
                "method": "POST",
                "postData": {
                    "encoding": "base64",
                    "text": base64.b64encode(template).decode("ascii"),
                },
                "headers": [{"name": "content-type", "value": "application/grpc-web+proto"}],
            }
        }]}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.har"
            path.write_text(json.dumps(har), encoding="utf-8")
            body, _ = load_livefeed_template(path)
        self.assertEqual(body, template)

    def test_builder_replaces_bounds_and_field_mask_preserving_unknown_fields(self):
        area = RadarArea("home", "Home", 40, 50, 100)
        template = sample_template()
        body = build_area_request_body(template, area)
        self.assertEqual(body[0], 0)
        self.assertEqual(int.from_bytes(body[1:5], "big"), len(body) - 5)
        payload, top, values, mask = unpack_request(body)
        self.assertGreater(values[1], 40)
        self.assertLess(values[2], 40)
        self.assertLess(values[3], 50)
        self.assertGreater(values[4], 50)
        self.assertEqual(mask, ["flight", "reg", "route", "type"])
        self.assertEqual(top[2][0].raw_value, length_field(1, b"settings-keep"))
        self.assertEqual(top[99][0].value, 12345)

    def test_builder_does_not_assume_fixed_template_length(self):
        template = sample_template() + length_field(101, b"an-extra-unknown-field")
        # Extend the gRPC frame length to include the extra protobuf field.
        payload = template[5:]
        template = bytes([0]) + len(payload).to_bytes(4, "big") + payload
        body = build_area_request_body(template, RadarArea("wide", "Wide", 20, 30, 250))
        self.assertGreater(len(body), 70)
        self.assertEqual(int.from_bytes(body[1:5], "big"), len(body) - 5)

    def test_antimeridian_crossing_is_rejected(self):
        area = RadarArea("edge", "Edge", 0, 179.9, 100)
        with self.assertRaises(HarTemplateError):
            build_area_request_body(sample_template(), area)

    def test_invalid_grpc_web_frame_length_is_rejected(self):
        with self.assertRaises(HarTemplateError):
            build_area_request_body(b"\\x00\\x00\\x00\\x00\\x05bad", RadarArea("a", "A", 0, 0, 100))

    def test_non_data_or_compressed_template_is_rejected(self):
        template = sample_template()
        with self.assertRaises(HarTemplateError):
            build_area_request_body(bytes([1]) + template[1:], RadarArea("a", "A", 0, 0, 100))


if __name__ == "__main__":
    unittest.main()
