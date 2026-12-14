"""Build the configured Collector runtime from local JSON settings and HAR."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Any

from ..archive.backup import BackupManager
from ..archive.capture_store import RawCaptureStore
from ..archive.capture_retention import RawCaptureRetentionManager, RawCaptureRetentionPolicy
from ..archive.enrichment_queue_store import EnrichmentQueueStore
from ..archive.repositories import AircraftRepository, FlightRepository, TrackRepository
from ..archive.retention import TrackRetentionManager, TrackRetentionPolicy
from ..archive.writer import ArchiveWriter
from ..api.server import CollectorApiServer
from ..config.settings import load_settings
from ..core.application import ApplicationCore
from ..core.events import EventBus
from ..network.areas import LiveFeedScheduler, RadarArea
from ..network.enrichment import EnrichmentQueue
from ..network.flight_details_executor import FlightDetailsExecutor
from ..network.har_template import load_livefeed_template
from ..network.livefeed_executor import LiveFeedExecutor
from ..network.rate_limiter import RateLimiter
from ..network.retry import RetryManager
from ..network.transport import Http2Transport
from .archive_maintenance import ArchiveMaintenanceService
from .flight_details_enrichment import FlightDetailsEnrichmentService
from .livefeed_collector import LiveFeedCollectorService


class RuntimeConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class CollectorRuntime:
    settings: dict[str, Any]
    root: Path
    event_bus: EventBus
    application_core: ApplicationCore
    aircraft_repository: AircraftRepository
    flight_repository: FlightRepository
    track_repository: TrackRepository
    archive_writer: ArchiveWriter
    retention_manager: TrackRetentionManager
    maintenance_service: ArchiveMaintenanceService
    backup_manager: BackupManager
    capture_store: RawCaptureStore
    raw_capture_retention_manager: RawCaptureRetentionManager
    scheduler: LiveFeedScheduler
    api_server: CollectorApiServer | None


def create_runtime(
    settings_path: str | Path,
    *,
    event_bus: EventBus | None = None,
    transport_factory: Callable[[float], Any] = Http2Transport,
) -> CollectorRuntime:
    """Create network, scheduler, archive and worker services from local settings.

    The HAR is read locally. Only its LiveFeed body and allowlisted headers are
    retained in memory; Cookie and Authorization are discarded.
    """
    path = Path(settings_path)
    settings = load_settings(path)
    fr24 = settings.get("fr24", {})
    har_path = str(fr24.get("har_path", "")).strip()
    if not har_path:
        raise RuntimeConfigurationError("Укажите путь к локальному HAR в настройках FR24")
    har_file = Path(har_path).expanduser()
    if not har_file.is_file():
        raise RuntimeConfigurationError(f"HAR-файл не найден: {har_file}")

    area_settings = settings.get("radar", {}).get("areas", [])
    if not area_settings:
        raise RuntimeConfigurationError("Добавьте хотя бы одну область радара в настройках")

    try:
        template, headers = load_livefeed_template(har_file)
        areas = [
            RadarArea(
                area_id=item["area_id"],
                name=item["name"],
                latitude=float(item["latitude"]),
                longitude=float(item["longitude"]),
                radius_km=float(item["radius_km"]),
                interval_seconds=float(item.get(
                    "interval_seconds", fr24.get("livefeed_interval_seconds", 10)
                )),
                priority=int(item.get("priority", 0)),
                enabled=bool(item.get("enabled", True)),
            )
            for item in area_settings
        ]
    except Exception as exc:
        raise RuntimeConfigurationError(f"Не удалось подготовить FR24 runtime: {exc}") from exc

    root = path.parent.parent
    root.mkdir(parents=True, exist_ok=True)
    bus = event_bus or EventBus()
    transport = transport_factory(float(fr24.get("timeout_seconds", 20)))
    writer = None
    api_server = None
    try:
        rate_limiter = RateLimiter(float(fr24.get("min_request_interval_seconds", 1.0)))
        retry_manager = RetryManager(
            base_delay_seconds=2.0,
            max_delay_seconds=300.0,
            max_attempts=5,
        )
        archive_root = root / "archive"
        aircraft_repository = AircraftRepository(archive_root)
        flight_repository = FlightRepository(archive_root)
        track_repository = TrackRepository(archive_root)
        capture_store = RawCaptureStore(root / "captures")
        archive_settings = settings.get("archive", {})
        retention_days = (
            None if archive_settings.get("track_retention_unlimited", False)
            else int(archive_settings.get("track_retention_days", 90))
        )
        max_size_gb = archive_settings.get("max_size_gb", 20)
        retention_policy = TrackRetentionPolicy(
            max_age_days=retention_days,
            max_size_bytes=int(max_size_gb * 1024**3) if max_size_gb is not None else None,
            protected_flight_ids=frozenset(archive_settings.get("protected_flight_ids", [])),
            protect_active_flights=True,
        )
        retention_manager = TrackRetentionManager(
            track_repository=track_repository,
            flight_repository=flight_repository,
            root=archive_root,
            policy=retention_policy,
        )
        raw_capture_days = (
            None if archive_settings.get("raw_capture_retention_unlimited", False)
            else int(archive_settings.get("raw_capture_retention_days", 14))
        )
        raw_capture_retention_manager = RawCaptureRetentionManager(
            capture_store=capture_store,
            policy=RawCaptureRetentionPolicy(
                max_age_days=raw_capture_days,
                max_size_bytes=int(archive_settings.get("raw_capture_max_size_gb", 5)) * 1024**3,
            ),
        )
        maintenance_service = ArchiveMaintenanceService(
            retention_manager,
            raw_capture_manager=raw_capture_retention_manager,
            auto_cleanup_enabled=bool(archive_settings.get("auto_cleanup_enabled", False)),
        )
        writer = ArchiveWriter(
            aircraft_repository,
            flight_repository,
            track_repository,
            max_queue_size=500,
        )
        backup_manager = BackupManager(
            root=root,
            settings_path=path,
            archive_writer=writer,
            track_repository=track_repository,
            har_path=har_file,
        )
        scheduler = LiveFeedScheduler(areas)
        livefeed_executor = LiveFeedExecutor(
            transport,
            rate_limiter=rate_limiter,
            retry_manager=retry_manager,
            capture_store=capture_store,
        )
        enrichment_service = None
        queue = None
        if settings.get("enrichment", {}).get("enabled", True):
            queue_store = EnrichmentQueueStore(archive_root / "enrichment_queue.json")
            queue = EnrichmentQueue(
                max_pending=1000,
                max_concurrency=int(settings.get("enrichment", {}).get("max_concurrency", 1)),
                state_store=queue_store,
            )
            details_executor = FlightDetailsExecutor(
                transport,
                headers=headers,
                rate_limiter=rate_limiter,
                retry_manager=retry_manager,
            )
            enrichment_service = FlightDetailsEnrichmentService(
                queue=queue,
                executor=details_executor,
                aircraft_repository=aircraft_repository,
                flight_repository=flight_repository,
                archive_writer=writer,
                event_bus=bus,
            )

        livefeed_service = LiveFeedCollectorService(
            template=template,
            headers=headers,
            scheduler=scheduler,
            executor=livefeed_executor,
            aircraft_repository=aircraft_repository,
            flight_repository=flight_repository,
            archive_writer=writer,
            event_bus=bus,
            enrichment_queue=queue,
        )

        application_core = ApplicationCore(
            livefeed_service=livefeed_service,
            enrichment_service=enrichment_service,
            maintenance_service=maintenance_service,
            event_bus=bus,
            closeables=(writer, transport),
        )
        api_settings = settings.get("api", {})
        if api_settings.get("enabled", True):
            def register_api_area(latitude: float, longitude: float, radius_nm: float) -> None:
                radius_km = radius_nm * 1.852
                existing = next(
                    (area for area in scheduler.areas if area.area_id == "api-v2"),
                    None,
                )
                if existing is not None and (
                    abs(existing.latitude - latitude) < 1e-5
                    and abs(existing.longitude - longitude) < 1e-5
                    and abs(existing.radius_km - radius_km) < 0.01
                ):
                    return
                scheduler.add_or_update(RadarArea(
                    area_id="api-v2",
                    name="API radar request",
                    latitude=latitude,
                    longitude=longitude,
                    radius_km=radius_km,
                    interval_seconds=float(fr24.get("livefeed_interval_seconds", 10)),
                    priority=100,
                    enabled=True,
                ))

            api_server = CollectorApiServer(
                flight_repository=flight_repository,
                aircraft_repository=aircraft_repository,
                host=str(api_settings.get("host", "0.0.0.0")),
                port=int(api_settings.get("port", 8767)),
                state_provider=lambda: application_core.state.value,
                area_request_callback=register_api_area,
            )
            api_server.start()
            application_core.closeables = (api_server, writer, transport)
        return CollectorRuntime(
            settings=settings,
            root=root,
            event_bus=bus,
            application_core=application_core,
            aircraft_repository=aircraft_repository,
            flight_repository=flight_repository,
            track_repository=track_repository,
            archive_writer=writer,
            retention_manager=retention_manager,
            maintenance_service=maintenance_service,
            backup_manager=backup_manager,
            capture_store=capture_store,
            raw_capture_retention_manager=raw_capture_retention_manager,
            scheduler=scheduler,
            api_server=api_server,
        )
    except Exception:
        if api_server is not None:
            api_server.close()
        if writer is not None:
            writer.close()
        transport.close()
        raise
