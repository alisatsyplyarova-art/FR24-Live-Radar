"""Typed parser for the verified FR24 ExtraFlightInfo protobuf message."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from model import Feed
from protobuf_parser import WT_LEN, WT_VARINT, collect_fields


class ExtraFlightInfoDecodeError(ValueError):
    pass


@dataclass(frozen=True)
class RouteInfo:
    origin: str | None = None
    destination: str | None = None
    diverted_to: str | None = None


@dataclass(frozen=True)
class ExtraFlightInfo:
    flight_number: str | None = None
    registration: str | None = None
    route: RouteInfo = field(default_factory=RouteInfo)
    aircraft_type: str | None = None
    squawk: int | None = None
    vertical_speed_fpm: int | None = None
    aircraft_age: str | None = None
    country_of_reg: int | None = None
    schedule: dict[str, int] = field(default_factory=dict)
    logo_id: int | None = None
    airspace: int | None = None
    ems_info: dict[str, int] = field(default_factory=dict)
    ems_availability: dict[str, bool] = field(default_factory=dict)
    icao_address: int | None = None
    operated_by_id: int | None = None
    squawk_availability: bool | None = None
    vspeed_availability: bool | None = None
    airspace_availability: bool | None = None
    airspace_id: str | None = None
    raw_fields: dict[int, list[str]] = field(default_factory=dict)
    validation_errors: tuple[str, ...] = ()

    @property
    def icao_hex(self) -> str | None:
        if self.icao_address is None:
            return None
        return f"{self.icao_address:06X}"


def _fields(data: bytes) -> dict[int, list[Any]]:
    try:
        return collect_fields(data)
    except (TypeError, ValueError) as exc:
        raise ExtraFlightInfoDecodeError(f"Invalid nested protobuf message: {exc}") from exc


def _varint(fields: dict[int, list[Any]], number: int, *, signed: bool = False) -> int | None:
    for item in reversed(fields.get(number, [])):
        if item.wire_type == WT_VARINT:
            value = int(item.value)
            if signed:
                value &= 0xFFFFFFFF
                if value >= 0x80000000:
                    value -= 0x100000000
            return value
    return None


def _string(fields: dict[int, list[Any]], number: int) -> str | None:
    for item in reversed(fields.get(number, [])):
        if item.wire_type == WT_LEN:
            try:
                return item.raw_value.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ExtraFlightInfoDecodeError(
                    f"ExtraFlightInfo string field {number} is not UTF-8"
                ) from exc
    return None


def _message(fields: dict[int, list[Any]], number: int) -> dict[int, list[Any]]:
    payloads = [
        item.raw_value for item in fields.get(number, [])
        if item.wire_type == WT_LEN
    ]
    if not payloads:
        return {}
    # Protobuf singular message occurrences merge; concatenation preserves that behavior.
    return _fields(b"".join(payloads))


def _raw(fields: dict[int, list[Any]]) -> dict[int, list[str]]:
    return {
        number: [item.raw_bytes.hex() for item in items]
        for number, items in fields.items()
    }


def parse_extra_flight_info(data: bytes) -> ExtraFlightInfo:
    fields = _fields(data)
    route_fields = _message(fields, 3)
    schedule_fields = _message(fields, 9)
    ems_fields = _message(fields, 12)
    availability_fields = _message(fields, 13)

    icao_address = _varint(fields, 14)
    errors: list[str] = []
    if icao_address is not None and not (1 <= icao_address <= 0xFFFFFF):
        errors.append(f"ICAO24 address outside 24-bit nonzero range: {icao_address}")
        icao_address = None

    schedule_names = {
        1: "std", 2: "etd", 3: "atd", 4: "sta",
        5: "eta", 6: "ata", 7: "progress_pct",
    }
    ems_names = {
        1: "qnh", 2: "amcp", 3: "afms", 4: "oat", 5: "ias",
        6: "tas", 7: "mach", 8: "agps", 9: "agpsdiff",
        10: "apflags", 11: "wind_dir", 12: "wind_speed", 13: "rs",
    }
    availability_names = {number: name for number, name in ems_names.items()}

    schedule = {
        name: value
        for number, name in schedule_names.items()
        if (value := _varint(schedule_fields, number, signed=True)) is not None
    }
    ems_info = {
        name: value
        for number, name in ems_names.items()
        if (value := _varint(ems_fields, number, signed=True)) is not None
    }
    ems_availability = {
        name: bool(value)
        for number, name in availability_names.items()
        if (value := _varint(availability_fields, number)) is not None
    }

    return ExtraFlightInfo(
        flight_number=_string(fields, 1),
        registration=_string(fields, 2),
        route=RouteInfo(
            origin=_string(route_fields, 1),
            destination=_string(route_fields, 2),
            diverted_to=_string(route_fields, 3),
        ),
        aircraft_type=_string(fields, 4),
        squawk=_varint(fields, 5, signed=True),
        vertical_speed_fpm=_varint(fields, 6, signed=True),
        aircraft_age=_string(fields, 7),
        country_of_reg=_varint(fields, 8, signed=True),
        schedule=schedule,
        logo_id=_varint(fields, 10, signed=True),
        airspace=_varint(fields, 11, signed=True),
        ems_info=ems_info,
        ems_availability=ems_availability,
        icao_address=icao_address,
        operated_by_id=_varint(fields, 15),
        squawk_availability=(
            bool(value) if (value := _varint(fields, 16)) is not None else None
        ),
        vspeed_availability=(
            bool(value) if (value := _varint(fields, 17)) is not None else None
        ),
        airspace_availability=(
            bool(value) if (value := _varint(fields, 18)) is not None else None
        ),
        airspace_id=_string(fields, 19),
        raw_fields=_raw(fields),
        validation_errors=tuple(errors),
    )


def parse_feed_extra_flight_info(feed: Feed) -> ExtraFlightInfo | None:
    items = feed.all_fields.get(13, [])
    payloads = [
        item.raw_value for item in items if item.wire_type == WT_LEN
    ]
    if not payloads:
        return None
    return parse_extra_flight_info(b"".join(payloads))
