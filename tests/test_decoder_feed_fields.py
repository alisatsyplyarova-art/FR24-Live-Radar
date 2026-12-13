import unittest

from analysis_context import AnalysisContext
from feed_decoder import decode_feed
from model import SourceRef
from protobuf_parser import encode_varint


def varint_field(number, value):
    return encode_varint(number << 3) + encode_varint(value & 0xFFFFFFFFFFFFFFFF)


class DecoderFeedFieldTests(unittest.TestCase):
    def test_track_altitude_speed_and_ground_fields_are_decoded(self):
        payload = (
            varint_field(1, 1001)
            + varint_field(4, 275)
            + varint_field(5, 35000)
            + varint_field(6, 440)
            + varint_field(10, 0)
        )
        feed = decode_feed(
            payload,
            SourceRef(http_record_index=1, frame_index=2, protobuf_message_index=0),
            AnalysisContext(),
        )
        self.assertEqual(feed.field_4, 275)
        self.assertEqual(feed.field_5, 35000)
        self.assertEqual(feed.field_6, 440)
        self.assertIs(feed.field_10, False)

    def test_negative_vertical_integer_fields_keep_signed_value(self):
        payload = (
            varint_field(1, 1001)
            + varint_field(4, -10)
            + varint_field(5, -500)
            + varint_field(6, -2)
        )
        feed = decode_feed(
            payload,
            SourceRef(http_record_index=1, frame_index=0, protobuf_message_index=0),
            AnalysisContext(),
        )
        self.assertEqual(feed.field_4, -10)
        self.assertEqual(feed.field_5, -500)
        self.assertEqual(feed.field_6, -2)


if __name__ == "__main__":
    unittest.main()
