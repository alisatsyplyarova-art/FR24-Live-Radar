"""Load a sanitized HAR LiveFeed request and rebuild its protobuf bounds."""
from __future__ import annotations

import base64
import json
import math
from pathlib import Path
import struct
from typing import Mapping

from protobuf_parser import encode_varint, iter_fields

from .areas import RadarArea
from .transport import sanitize_request_headers


LIVEFEED_URL = "https://data-feed.flightradar24.com/fr24.feed.api.v1.Feed/LiveFeed"
DEFAULT_FIELD_MASK = ("flight", "reg", "route", "type")


class HarTemplateError(ValueError):
    pass


def load_livefeed_template(path: str | Path) -> tuple[bytes, dict[str, str]]:
    """Extract only the outgoing LiveFeed body and allowlisted headers."""
    har_path = Path(path)
    try:
        with har_path.open("r", encoding="utf-8-sig") as stream:
            har = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise HarTemplateError(f"Cannot read HAR template: {exc}") from exc

    if not isinstance(har, dict):
        raise HarTemplateError("HAR root must be an object")
    entries = har.get("log", {}).get("entries", [])
    if not isinstance(entries, list):
        raise HarTemplateError("HAR log.entries must be a list")

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        request = entry.get("request", {})
        if not isinstance(request, dict):
            continue
        post_data = request.get("postData", {})
        if request.get("url") != LIVEFEED_URL or request.get("method") != "POST":
            continue
        if not isinstance(post_data, dict):
            continue
        text = post_data.get("text")
        if not isinstance(text, str) or not text:
            continue
        try:
            body = (
                base64.b64decode(text, validate=True)
                if post_data.get("encoding") == "base64"
                else text.encode("latin1")
            )
        except (ValueError, UnicodeEncodeError) as exc:
            raise HarTemplateError(f"Invalid HAR request body encoding: {exc}") from exc

        raw_headers = request.get("headers", [])
        if not isinstance(raw_headers, list):
            raise HarTemplateError("HAR request.headers must be a list")
        headers = {
            item.get("name", ""): item.get("value", "")
            for item in raw_headers
            if isinstance(item, dict)
        }
        safe_headers = sanitize_request_headers(headers)
        if "content-type" not in {key.lower() for key in safe_headers}:
            raise HarTemplateError("HAR LiveFeed request has no content-type header")
        _unwrap_request_frame(body)
        return body, safe_headers

    raise HarTemplateError("POST LiveFeed request with a body was not found in HAR")


def _unwrap_request_frame(body: bytes) -> bytes:
    if len(body) < 5:
        raise HarTemplateError("HAR LiveFeed request is shorter than a gRPC-Web frame")
    if body[0] != 0:
        raise HarTemplateError("Compressed or trailer frame is not a valid LiveFeed request template")
    declared_size = int.from_bytes(body[1:5], "big")
    if declared_size != len(body) - 5:
        raise HarTemplateError("HAR LiveFeed gRPC-Web frame length does not match body size")
    return body[5:]


def _length_field(number: int, payload: bytes) -> bytes:
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def _fixed32_field(number: int, value: float) -> bytes:
    return encode_varint((number << 3) | 5) + struct.pack("<f", value)


def _replace_fields(payload: bytes, replacements: Mapping[int, bytes]) -> bytes:
    """Replace scalar/message fields while preserving every unrelated raw field."""
    output = bytearray()
    emitted: set[int] = set()
    try:
        fields = list(iter_fields(payload))
    except (TypeError, ValueError) as exc:
        raise HarTemplateError(f"Invalid protobuf message in HAR template: {exc}") from exc
    for item in fields:
        replacement = replacements.get(item.number)
        if replacement is None:
            output.extend(item.raw_bytes)
        elif item.number not in emitted:
            output.extend(replacement)
            emitted.add(item.number)
    for number, replacement in replacements.items():
        if number not in emitted:
            output.extend(replacement)
    return bytes(output)


def _request_payload(template: bytes) -> bytes:
    return _unwrap_request_frame(template)


def build_area_request_body(
    template: bytes,
    area: RadarArea,
    *,
    field_mask: tuple[str, ...] = DEFAULT_FIELD_MASK,
) -> bytes:
    """Rebuild a gRPC-Web LiveFeedRequest, preserving unknown protobuf fields.

    The HAR body is parsed as protobuf wire format. No byte offsets or fixed
    request length are assumed. Bounds and the standard field mask are replaced
    while all unrelated request settings are retained byte-for-byte.
    """
    if not all(math.isfinite(value) for value in (
        area.latitude, area.longitude, area.radius_km, area.interval_seconds
    )):
        raise HarTemplateError("Radar area values must be finite")

    angular = area.radius_km / 6371.0088
    lat_delta = math.degrees(angular)
    north = min(90.0, area.latitude + lat_delta)
    south = max(-90.0, area.latitude - lat_delta)
    if abs(area.latitude) + lat_delta >= 90.0:
        lon_delta = 180.0
    else:
        ratio = math.sin(angular) / math.cos(math.radians(area.latitude))
        lon_delta = math.degrees(math.asin(min(1.0, max(-1.0, ratio))))
    west = area.longitude - lon_delta
    east = area.longitude + lon_delta
    if west < -180.0 or east > 180.0:
        raise HarTemplateError("Radar area crosses the antimeridian; split or reposition the area")

    payload = _request_payload(template)
    try:
        top_fields = list(iter_fields(payload))
        bounds_fields = [
            item for item in top_fields if item.number == 1 and item.wire_type == 2
        ]
        if len(bounds_fields) != 1:
            raise HarTemplateError("LiveFeedRequest must contain exactly one bounds message")
        bounds_payload = bounds_fields[0].raw_value
        bounds_items = list(iter_fields(bounds_payload))
    except (TypeError, ValueError) as exc:
        if isinstance(exc, HarTemplateError):
            raise
        raise HarTemplateError(f"Invalid LiveFeedRequest protobuf: {exc}") from exc

    present = {
        item.number: item
        for item in bounds_items
        if item.number in (1, 2, 3, 4) and item.wire_type == 5
    }
    if set(present) != {1, 2, 3, 4}:
        raise HarTemplateError("LiveFeedRequest bounds are missing one or more coordinates")

    new_bounds = _replace_fields(bounds_payload, {
        1: _fixed32_field(1, north),
        2: _fixed32_field(2, south),
        3: _fixed32_field(3, west),
        4: _fixed32_field(4, east),
    })
    mask_payload = b"".join(_length_field(1, path.encode("utf-8")) for path in field_mask)
    new_payload = _replace_fields(payload, {
        1: _length_field(1, new_bounds),
        10: _length_field(10, mask_payload),
    })
    return b"\\x00" + len(new_payload).to_bytes(4, "big") + new_payload
