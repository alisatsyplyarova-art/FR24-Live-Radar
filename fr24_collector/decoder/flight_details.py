"""Typed FlightDetails gRPC-Web request/response decoder without generated-code dependency."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
import struct
from typing import Any

from grpc_web import decode_grpc_web_body
from protobuf_parser import WT_32BIT, WT_64BIT, WT_LEN, WT_VARINT, collect_fields, encode_varint


FLIGHT_DETAILS_URL = "https://data-feed.flightradar24.com/fr24.feed.api.v1.Feed/FlightDetails"


class FlightDetailsError(RuntimeError):
    pass


class FlightNotFoundError(FlightDetailsError):
    pass


class FlightDetailsProtocolError(FlightDetailsError):
    pass


class FlightDetailsGrpcError(FlightDetailsProtocolError):
    def __init__(self, status: int, message: str):
        self.status = status
        self.grpc_message = message
        super().__init__(f"FlightDetails gRPC status {status}: {message}")


class FlightDetailsDataStatus(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"


@dataclass(frozen=True)
class FlightDetailsResult:
    flight_id: int
    icao_address: int | None
    icao_hex: str | None
    data_status: FlightDetailsDataStatus
    aircraft_info: dict[str, Any]
    schedule_info: dict[str, Any]
    flight_progress: dict[str, Any]
    flight_info: dict[str, Any]
    flight_plan: dict[str, Any]
    flight_trail_list: tuple[dict[str, Any], ...]
    position_buffer: tuple[dict[str, int], ...]
    raw_payload_hex: str


def _validate_flight_id(flight_id: int) -> int:
    if isinstance(flight_id, bool) or not isinstance(flight_id, int):
        raise FlightDetailsError("flight_id must be an integer")
    if not 0 <= flight_id <= 0xFFFFFFFF:
        raise FlightDetailsError("flight_id must fit uint32")
    return flight_id


def build_flight_details_request(
    flight_id: int,
    *,
    verbose: bool = True,
    restriction_mode: int = 0,
) -> bytes:
    """Build gRPC-Web request with fixed32 flight_id and explicit options."""
    identifier = _validate_flight_id(flight_id)
    if not isinstance(verbose, bool):
        raise FlightDetailsError("verbose must be a boolean")
    if isinstance(restriction_mode, bool) or not isinstance(restriction_mode, int) or restriction_mode not in (0, 1, 2):
        raise FlightDetailsError("restriction_mode must be 0, 1 or 2")
    protobuf = (
        b"\x0d" + struct.pack("<I", identifier)
        + encode_varint((2 << 3) | 0) + encode_varint(restriction_mode)
        + encode_varint((3 << 3) | 0) + encode_varint(int(verbose))
    )
    return b"\x00" + len(protobuf).to_bytes(4, "big") + protobuf


def _fields(data: bytes) -> dict[int, list[Any]]:
    try:
        return collect_fields(data)
    except (TypeError, ValueError) as exc:
        raise FlightDetailsProtocolError(f"Invalid nested protobuf: {exc}") from exc


def _last_varint(fields, number: int, *, signed: bool = False) -> int | None:
    for item in reversed(fields.get(number, [])):
        if item.wire_type == WT_VARINT:
            value = int(item.value)
            if signed:
                value &= 0xFFFFFFFF
                if value >= 0x80000000:
                    value -= 0x100000000
            return value
    return None


def _last_string(fields, number: int) -> str | None:
    for item in reversed(fields.get(number, [])):
        if item.wire_type == WT_LEN:
            try:
                return item.raw_value.decode("utf-8") or None
            except UnicodeDecodeError as exc:
                raise FlightDetailsProtocolError(
                    f"Invalid UTF-8 in protobuf string field {number}"
                ) from exc
    return None


def _last_float(fields, number: int, *, double: bool = False) -> float | None:
    wire = WT_64BIT if double else WT_32BIT
    for item in reversed(fields.get(number, [])):
        if item.wire_type == wire:
            value = struct.unpack("<d" if double else "<f", item.raw_value)[0]
            if not math.isfinite(value):
                raise FlightDetailsProtocolError(f"Non-finite protobuf numeric field {number}")
            return value
    return None


def _nested(fields, number: int) -> dict[int, list[Any]]:
    payloads = [item.raw_value for item in fields.get(number, []) if item.wire_type == WT_LEN]
    return _fields(b"".join(payloads)) if payloads else {}


def _parse_image(data: bytes) -> dict[str, Any]:
    fields = _fields(data)
    return {
        key: value for key, value in {
            "url": _last_string(fields, 1),
            "copyright": _last_string(fields, 2),
            "thumbnail": _last_string(fields, 3),
            "medium": _last_string(fields, 4),
            "large": _last_string(fields, 5),
            "sideview": _last_string(fields, 6),
        }.items() if value is not None
    }


def _parse_aircraft_info(fields) -> dict[str, Any]:
    info = {
        "icao_address": _last_varint(fields, 1),
        "registration": _last_string(fields, 2),
        "country_of_reg": _last_varint(fields, 3, signed=True),
        "aircraft_type": _last_string(fields, 4),
        "full_description": _last_string(fields, 6),
        "msn": _last_string(fields, 7),
        "service": _last_varint(fields, 8),
        "ac_birth_date": _last_string(fields, 9),
        "ac_age": _last_varint(fields, 10),
        "is_test_flight": _last_varint(fields, 12),
        "msn_available": _last_varint(fields, 13),
        "age_available": _last_varint(fields, 14),
        "registered_owners": _last_string(fields, 15),
        "is_country_of_reg_available": _last_varint(fields, 16),
        "images": tuple(
            _parse_image(item.raw_value)
            for item in fields.get(11, []) if item.wire_type == WT_LEN
        ),
    }
    for name in ("is_test_flight", "msn_available", "age_available", "is_country_of_reg_available"):
        if info[name] is not None:
            info[name] = bool(info[name])
    return {key: value for key, value in info.items() if value is not None and value != ()} | {
        "images": info["images"]
    }


def _parse_schedule(fields) -> dict[str, Any]:
    names = {
        1: "flight_number", 2: "operated_by_id", 3: "painted_as_id",
        4: "origin_id", 5: "destination_id", 6: "diverted_to_id",
        7: "scheduled_departure", 8: "scheduled_arrival",
        9: "actual_departure", 10: "actual_arrival",
    }
    result = {
        name: (_last_string(fields, number) if number == 1 else _last_varint(fields, number))
        for number, name in names.items()
    }
    for number, name in ((11, "arrival_terminal"), (12, "arrival_gate"), (13, "baggage_belt")):
        result[name] = _last_string(fields, number)
    return {key: value for key, value in result.items() if value is not None}


def _parse_progress(fields) -> dict[str, Any]:
    names = {
        1: "traversed_distance_m", 2: "remaining_distance_m",
        3: "elapsed_time_s", 4: "remaining_time_s", 5: "eta",
        6: "great_circle_distance_m", 7: "mean_flight_time_s",
        8: "flight_stage", 9: "delay_status", 10: "progress_pct",
    }
    return {
        name: value
        for number, name in names.items()
        if (value := _last_varint(fields, number, signed=number in (3, 4))) is not None
    }


def _parse_flight_info(fields) -> dict[str, Any]:
    names = {
        1: "fr24_id", 4: "track_deg", 5: "altitude_ft", 6: "ground_speed_kt",
        7: "status", 8: "timestamp_ms", 9: "on_ground", 11: "fr24_data_source",
        14: "squawk_availability", 15: "squawk", 16: "vspeed_availability",
        17: "vertical_speed_fpm", 18: "airspace_availability",
        21: "server_time_ms",
    }
    result: dict[str, Any] = {}
    for number, name in names.items():
        value = _last_varint(fields, number, signed=number in (4, 5, 6, 15, 17))
        if value is not None:
            result[name] = bool(value) if number in (9, 14, 16, 18) else value
    for number, name in ((10, "callsign"), (19, "airspace"), (20, "airspace_id")):
        value = _last_string(fields, number)
        if value is not None:
            result[name] = value
    for number, name in ((2, "latitude"), (3, "longitude")):
        value = _last_float(fields, number)
        if value is not None:
            result[name] = value
    ems_names = {
        1: "qnh", 2: "amcp", 3: "afms", 4: "oat", 5: "ias",
        6: "tas", 7: "mach", 8: "agps", 9: "agpsdiff",
        10: "apflags", 11: "wind_dir", 12: "wind_speed", 13: "rs",
    }
    ems_fields = _nested(fields, 13)
    result["ems_info"] = {
        name: value for number, name in ems_names.items()
        if (value := _last_varint(ems_fields, number, signed=True)) is not None
    }
    availability_fields = _nested(fields, 12)
    result["ems_availability"] = {
        name: bool(value) for number, name in ems_names.items()
        if (value := _last_varint(availability_fields, number)) is not None
    }
    return result


def _parse_fix_fields(fields) -> dict[str, Any]:
    coordinate = _nested(fields, 3)
    point = _nested(coordinate, 2)
    return {
        "airport": _last_string(fields, 1),
        "area": _last_string(fields, 2),
        "coordinate_code": _last_string(coordinate, 1),
        "latitude_e5": _last_varint(point, 1, signed=True),
        "longitude_e5": _last_varint(point, 2, signed=True),
    }


def _parse_fix(data: bytes) -> dict[str, Any]:
    return _parse_fix_fields(_fields(data))


def _parse_alt_arrival(data: bytes) -> dict[str, Any]:
    fields = _fields(data)
    arrival = _nested(fields, 1)
    result = _parse_fix_fields(arrival) if arrival else {}
    length = _last_float(fields, 2)
    if length is not None:
        result["length"] = length
    return result


def _parse_flight_plan(fields) -> dict[str, Any]:
    result = {
        "departure": _last_string(fields, 1),
        "destination": _last_string(fields, 2),
        "flight_plan_icao": _last_string(fields, 3),
        "length": _last_float(fields, 4, double=True),
        "alternate_1": tuple(
            _parse_alt_arrival(item.raw_value)
            for item in fields.get(5, []) if item.wire_type == WT_LEN
        ),
        "alternate_2": tuple(
            _parse_alt_arrival(item.raw_value)
            for item in fields.get(6, []) if item.wire_type == WT_LEN
        ),
        "waypoints": tuple(
            {
                "latitude_e5": _last_varint(_fields(item.raw_value), 1, signed=True),
                "longitude_e5": _last_varint(_fields(item.raw_value), 2, signed=True),
            }
            for item in fields.get(7, []) if item.wire_type == WT_LEN
        ),
    }
    return {key: value for key, value in result.items() if value is not None}


def _parse_trail_point(data: bytes) -> dict[str, Any]:
    fields = _fields(data)
    result = {
        "timestamp": _last_varint(fields, 1),
        "latitude": _last_float(fields, 2),
        "longitude": _last_float(fields, 3),
        "altitude_ft": _last_varint(fields, 4, signed=True),
        "ground_speed_kt": _last_varint(fields, 5),
        "track_deg": _last_varint(fields, 6),
        "vertical_speed_fpm": _last_varint(fields, 7, signed=True),
        "fr24_data_source": _last_varint(fields, 8),
    }
    return {key: value for key, value in result.items() if value is not None}


def _parse_position_buffer(fields) -> tuple[dict[str, int], ...]:
    result = []
    for item in fields.get(1, []):
        if item.wire_type != WT_LEN:
            continue
        point = _fields(item.raw_value)
        values = {
            "delta_lat": _last_varint(point, 1, signed=True),
            "delta_lon": _last_varint(point, 2, signed=True),
            "delta_ms": _last_varint(point, 3),
        }
        if all(value is not None for value in values.values()):
            result.append(values)
    return tuple(result)


def _extract_response_payload(body: bytes) -> bytes:
    try:
        frames = decode_grpc_web_body(body)
    except Exception as exc:
        raise FlightDetailsProtocolError(f"Invalid gRPC-Web framing: {exc}") from exc
    data_frames: list[bytes] = []
    trailer_status: str | None = None
    trailer_message = ""
    trailer_found = False
    for frame in frames:
        if frame.is_trailer:
            if trailer_found:
                raise FlightDetailsProtocolError("Multiple gRPC-Web trailers received")
            trailer_found = True
            trailer = frame.payload.decode("ascii", errors="replace")
            for line in trailer.replace("\r\n", "\n").split("\n"):
                if ":" not in line:
                    continue
                key, value = line.split(":", 1)
                if key.strip().lower() == "grpc-status":
                    trailer_status = value.strip()
                elif key.strip().lower() == "grpc-message":
                    trailer_message = value.strip()
            continue
        if trailer_found:
            raise FlightDetailsProtocolError("Data frame received after trailer")
        if frame.is_compressed:
            raise FlightDetailsProtocolError("Compressed FlightDetails frames are not supported")
        data_frames.append(frame.payload)

    if not trailer_found or trailer_status is None:
        raise FlightDetailsProtocolError("FlightDetails response has no grpc-status trailer")
    if trailer_status == "5":
        raise FlightNotFoundError(trailer_message or "Flight not found")
    if trailer_status != "0":
        try:
            status_code = int(trailer_status)
        except ValueError as exc:
            raise FlightDetailsProtocolError(
                f"Invalid FlightDetails grpc-status: {trailer_status!r}"
            ) from exc
        raise FlightDetailsGrpcError(status_code, trailer_message)
    if len(data_frames) != 1:
        raise FlightDetailsProtocolError(
            f"Expected exactly one FlightDetails data frame, received {len(data_frames)}"
        )
    return data_frames[0]


def decode_flight_details_response(body: bytes, flight_id: int) -> FlightDetailsResult:
    identifier = _validate_flight_id(flight_id)
    payload = _extract_response_payload(body)
    response = _fields(payload)
    aircraft_fields = _nested(response, 1)
    if not aircraft_fields:
        raise FlightDetailsProtocolError("FlightDetailsResponse has no AircraftInfo")

    icao_address = _last_varint(aircraft_fields, 1)
    if icao_address is None or icao_address == 0:
        data_status = FlightDetailsDataStatus.PARTIAL
        icao_address = None
        icao_hex = None
    elif 0 < icao_address <= 0xFFFFFF:
        data_status = FlightDetailsDataStatus.COMPLETE
        icao_hex = f"{icao_address:06X}"
    else:
        raise FlightDetailsProtocolError(f"Invalid ICAO24 address: {icao_address}")

    flight_info = _parse_flight_info(_nested(response, 4))
    response_flight_id = flight_info.get("fr24_id")
    if response_flight_id is not None and response_flight_id != identifier:
        raise FlightDetailsProtocolError(
            f"FlightDetails response ID {response_flight_id} does not match request {identifier}"
        )

    return FlightDetailsResult(
        flight_id=identifier,
        icao_address=icao_address,
        icao_hex=icao_hex,
        data_status=data_status,
        aircraft_info=_parse_aircraft_info(aircraft_fields),
        schedule_info=_parse_schedule(_nested(response, 2)),
        flight_progress=_parse_progress(_nested(response, 3)),
        flight_info=flight_info,
        flight_plan=_parse_flight_plan(_nested(response, 5)),
        flight_trail_list=tuple(
            _parse_trail_point(item.raw_value)
            for item in response.get(6, []) if item.wire_type == WT_LEN
        ),
        position_buffer=_parse_position_buffer(_nested(response, 7)),
        raw_payload_hex=payload.hex(),
    )
