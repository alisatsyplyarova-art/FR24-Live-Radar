"""Local archive analytics; never performs additional FR24 network requests."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AnalysisSnapshot:
    flight_count: int
    aircraft_count: int
    track_point_count: int
    active_flight_count: int
    completed_flight_count: int
    flights_with_icao24: int
    flights_with_registration: int
    flights_with_aircraft_type: int
    flights_with_route: int
    average_altitude_ft: float | None
    average_ground_speed_kt: float | None
    statuses: tuple[tuple[str, int], ...]
    track_sources: tuple[tuple[str, int], ...]
    origins: tuple[tuple[str, int], ...]
    destinations: tuple[tuple[str, int], ...]
    routes: tuple[tuple[str, int], ...]


def _value(item: Any) -> Any:
    if item is None:
        return None
    return getattr(item, "value", item)


def build_analysis_snapshot(
    flight_repository,
    aircraft_repository,
    track_repository,
) -> AnalysisSnapshot:
    """Aggregate current file archive into a deterministic local-only snapshot."""
    flights = flight_repository.list_all()
    aircraft = aircraft_repository.list_all()
    statuses: Counter[str] = Counter()
    sources: Counter[str] = Counter()
    origins: Counter[str] = Counter()
    destinations: Counter[str] = Counter()
    routes: Counter[str] = Counter()
    altitudes: list[float] = []
    speeds: list[float] = []
    track_count = 0
    active = completed = with_icao = with_registration = with_type = with_route = 0

    for flight in flights:
        status = str(_value(getattr(flight, "status", None)) or "unknown")
        statuses[status] += 1
        if status == "active":
            active += 1
        if status == "completed":
            completed += 1
        if _value(getattr(flight, "aircraft_icao24", None)):
            with_icao += 1
        if _value(getattr(flight, "registration", None)):
            with_registration += 1
        if _value(getattr(flight, "aircraft_type", None)):
            with_type += 1

        origin = _value(getattr(flight, "origin", None))
        destination = _value(getattr(flight, "destination", None))
        if origin:
            origins[str(origin)] += 1
        if destination:
            destinations[str(destination)] += 1
        if origin and destination:
            with_route += 1
            routes[f"{origin} → {destination}"] += 1

        for point in track_repository.list(str(flight.fr24_id)):
            track_count += 1
            source = _value(getattr(point, "source", None)) or "unknown"
            sources[str(source)] += 1
            altitude = getattr(point, "altitude_ft", None)
            speed = getattr(point, "ground_speed_kt", None)
            if altitude is not None:
                altitudes.append(float(altitude))
            if speed is not None:
                speeds.append(float(speed))

    def ranked(counter: Counter[str]) -> tuple[tuple[str, int], ...]:
        return tuple(sorted(counter.items(), key=lambda item: (-item[1], item[0])))

    return AnalysisSnapshot(
        flight_count=len(flights),
        aircraft_count=len(aircraft),
        track_point_count=track_count,
        active_flight_count=active,
        completed_flight_count=completed,
        flights_with_icao24=with_icao,
        flights_with_registration=with_registration,
        flights_with_aircraft_type=with_type,
        flights_with_route=with_route,
        average_altitude_ft=(sum(altitudes) / len(altitudes) if altitudes else None),
        average_ground_speed_kt=(sum(speeds) / len(speeds) if speeds else None),
        statuses=ranked(statuses),
        track_sources=ranked(sources),
        origins=ranked(origins),
        destinations=ranked(destinations),
        routes=ranked(routes),
    )
