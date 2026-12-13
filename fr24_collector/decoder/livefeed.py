"""Bridge validated gRPC-Web frames to the existing researched protobuf decoder.

This adapter intentionally does not map the legacy Feed.field_1 value to
Aircraft ICAO24 or Flight FR24 ID. That identity mapping requires verified
protocol evidence and is handled in a later domain-adapter stage.
"""
from __future__ import annotations

from dataclasses import dataclass

from analysis_context import AnalysisContext
from feed_decoder import decode_feed_response
from model import Feed, FeedResponse, SourceRef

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
    request_index: int
    grpc_status: int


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
    for message_index, payload in enumerate(result.data_frames):
        source = SourceRef(
            http_record_index=request_index,
            frame_index=message_index,
            protobuf_message_index=0,
        )
        decoded = decode_feed_response(payload, source, AnalysisContext())
        responses.append(decoded)
        feeds.extend(decoded.feeds)

    return DecodedLiveFeed(
        responses=tuple(responses),
        feeds=tuple(feeds),
        request_index=request_index,
        grpc_status=0,
    )
