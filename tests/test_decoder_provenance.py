import unittest

from feed_decoder import build_track
from model import Feed, SourceRef


class DecoderProvenanceTests(unittest.TestCase):
    def test_track_source_frame_uses_grpc_frame_index_not_http_request_index(self):
        feed = Feed(
            field_2=10.0,
            field_3=20.0,
            field_15=1_700_000_000_000,
            source=SourceRef(http_record_index=42, frame_index=3, protobuf_message_index=0),
        )
        points = build_track(feed)
        self.assertEqual(len(points), 1)
        self.assertEqual(points[0].source_frame, 3)


if __name__ == "__main__":
    unittest.main()
