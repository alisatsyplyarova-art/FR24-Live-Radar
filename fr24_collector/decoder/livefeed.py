"""Bridge gRPC-Web frames to the existing protobuf decoder, including selected flights."""
from __future__ import annotations

from dataclasses import dataclass

from analysis_context import AnalysisContext
from feed_decoder import decode_feed, decode_feed_response
from model import Feed, FeedResponse, SourceRef
from protobuf_parser import WT_LEN, collect_fields

from ..network.grpc_web_response import parse_grpc_web_response


class GrpcRpcError(RuntimeError):
    def __init__(self, status: int | None, message: str | None):
        self.status = status
        self.grpc_message = message
        super().__init__(f"gRPC request did not succeed (status={status}, message={message!r})")


@dataclass(frozen=True)
class DecodedLiveFeed:
    responses: tuple[FeedResponse, ...]
    feeds: tuple[Feed, ...]
    selected_feeds: tuple[Feed, ...]
    request_index: int
    grpc_status: int
    capture_path: str | None = None
    capture_error: str | None = None


def decode_livefeed_body(body: bytes, request_index: int) -> DecodedLiveFeed:
    result = parse_grpc_web_response(body)
    if result.grpc_status != 0:
        raise GrpcRpcError(result.grpc_status, result.grpc_message)
    if result.compressed_frames:
        raise ValueError(
            "Compressed gRPC-Web data frames are not supported yet: "
            + ", ".join(map(str, result.compressed_frames))
        )

    responses: list[FeedResponse] = []
    feeds: list[Feed] = []
    selected_feeds: list[Feed] = []
    for message_index, payload in enumerate(result.data_frames):
        source = SourceRef(
            http_record_index=request_index,
            frame_index=message_index,
            protobuf_message_index=0,
        )
        context = AnalysisContext()
        decoded = decode_feed_response(payload, source, context)
        responses.append(decoded)
        feeds.extend(decoded.feeds)

        # The legacy FeedResponse model does not expose LiveFeedResponse field 3.
        # Decode selected_flight_list explicitly instead of silently discarding it.
        try:
            response_fields = collect_fields(payload)
        except ValueError as exc:
            raise ValueError(f"Invalid LiveFeedResponse protobuf: {exc}") from exc
        for item in response_fields.get(3, []):
            if item.wire_type == WT_LEN:
                selected = decode_feed(item.raw_value, source, context)
                selected_feeds.append(selected)
                feeds.append(selected)

    return DecodedLiveFeed(
        responses=tuple(responses),
        feeds=tuple(feeds),
        selected_feeds=tuple(selected_feeds),
        request_index=request_index,
        grpc_status=0,
    )
