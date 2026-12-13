"""gRPC-Web response frame and trailer validation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from grpc_web import GrpcWebFrame, decode_grpc_web_body


@dataclass(frozen=True)
class GrpcWebResult:
    data_frames: tuple[bytes, ...]
    grpc_status: int | None
    grpc_message: str | None
    compressed_frames: tuple[int, ...]

    @property
    def rpc_succeeded(self) -> bool:
        return self.grpc_status == 0


def _parse_trailers(payload: bytes) -> dict[str, str]:
    text = payload.decode("ascii", errors="replace")
    result: dict[str, str] = {}
    for line in text.replace("\r\n", "\n").split("\n"):
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        result[key.strip().lower()] = value.strip()
    return result


def parse_grpc_web_response(body: bytes) -> GrpcWebResult:
    frames = decode_grpc_web_body(body)
    data_frames: list[bytes] = []
    compressed: list[int] = []
    trailer_values: dict[str, str] = {}
    trailer_count = 0

    for index, frame in enumerate(frames):
        if frame.is_trailer:
            trailer_count += 1
            trailer_values.update(_parse_trailers(frame.payload))
            continue
        if frame.is_compressed:
            compressed.append(index)
            continue
        data_frames.append(frame.payload)

    if trailer_count > 1:
        raise ValueError("Multiple gRPC-Web trailer frames are not supported")
    raw_status = trailer_values.get("grpc-status")
    try:
        grpc_status = int(raw_status) if raw_status is not None else None
    except ValueError as exc:
        raise ValueError(f"Invalid grpc-status trailer: {raw_status!r}") from exc

    return GrpcWebResult(
        data_frames=tuple(data_frames),
        grpc_status=grpc_status,
        grpc_message=trailer_values.get("grpc-message"),
        compressed_frames=tuple(compressed),
    )
