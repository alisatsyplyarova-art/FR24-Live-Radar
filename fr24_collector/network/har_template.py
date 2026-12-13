"""Read a local HAR request template without retaining sensitive HAR content."""
from __future__ import annotations

import base64
import json
import math
from pathlib import Path
import struct
from typing import Any

from .areas import RadarArea
from .transport import sanitize_request_headers


LIVEFEED_URL = "https://data-feed.flightradar24.com/fr24.feed.api.v1.Feed/LiveFeed"
_EXPECTED_PREFIX = bytes((0, 0, 0, 0, 65, 10, 20))
_EXPECTED_TAGS = (13, 21, 29, 37)
_COORD_OFFSETS = (8, 13, 18, 23)


class HarTemplateError(ValueError):
    pass


def load_livefeed_template(path: str | Path) -> tuple[bytes, dict[str, str]]:
    """Extract only LiveFeed body and allowlisted headers from a local HAR file."""
    har_path = Path(path)
    try:
        with har_path.open("r", encoding="utf-8-sig") as stream:
            har = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise HarTemplateError(f"Cannot read HAR template: {exc}") from exc

    entries = har.get("log", {}).get("entries", [])
    if not isinstance(entries, list):
        raise HarTemplateError("HAR log.entries must be a list")

    for entry in entries:
        request = entry.get("request", {})
        post_data = request.get("postData", {})
        if request.get("url") != LIVEFEED_URL or request.get("method") != "POST":
            continue
        text = post_data.get("text")
        if not isinstance(text, str) or not text:
            continue
        try:
            body = base64.b64decode(text, validate=True) if post_data.get("encoding") == "base64" else text.encode("latin1")
        except (ValueError, UnicodeEncodeError) as exc:
            raise HarTemplateError(f"Invalid HAR request body encoding: {exc}") from exc
        headers = {
            item.get("name", ""): item.get("value", "")
            for item in request.get("headers", [])
            if isinstance(item, dict)
        }
        safe_headers = sanitize_request_headers(headers)
        if "content-type" not in {key.lower() for key in safe_headers}:
            raise HarTemplateError("HAR LiveFeed request has no content-type header")
        _validate_template(body)
        return body, safe_headers

    raise HarTemplateError("POST LiveFeed request with a body was not found in HAR")


def _validate_template(template: bytes) -> None:
    if len(template) != 70:
        raise HarTemplateError(f"Unexpected LiveFeed template size: {len(template)} (expected 70)")
    if template[:7] != _EXPECTED_PREFIX:
        raise HarTemplateError("Unexpected LiveFeed protobuf template prefix")
    if tuple(template[offset] for offset in (7, 12, 17, 22)) != _EXPECTED_TAGS:
        raise HarTemplateError("Unexpected LiveFeed coordinate field tags")


def build_area_request_body(template: bytes, area: RadarArea) -> bytes:
    """Replace the four float32 bounding coordinates in a validated request."""
    _validate_template(template)
    if not all(math.isfinite(value) for value in (area.latitude, area.longitude, area.radius_km)):
        raise HarTemplateError("Radar area values must be finite")
    angular = area.radius_km / 6371.0088
    lat_delta = math.degrees(angular)
    north = min(90.0, area.latitude + lat_delta)
    south = max(-90.0, area.latitude - lat_delta)
    if abs(area.latitude) + lat_delta >= 90.0:
        lon_delta = 180.0
    else:
        ratio = math.sin(angular) / math.cos(math.radians(area.latitude))
        if not -1.0 <= ratio <= 1.0:
            lon_delta = 180.0
        else:
            lon_delta = math.degrees(math.asin(ratio))
    west = area.longitude - lon_delta
    east = area.longitude + lon_delta
    if west < -180.0 or east > 180.0:
        raise HarTemplateError("Radar area crosses the antimeridian; split or reposition the area")

    result = bytearray(template)
    for offset, value in zip(_COORD_OFFSETS, (north, south, west, east)):
        struct.pack_into("<f", result, offset, value)
    return bytes(result)
