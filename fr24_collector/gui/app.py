"""Desktop application entry point."""
from __future__ import annotations

import logging
import os
from pathlib import Path
import sys

from ..config.settings import load_settings, save_settings
from ..core.diagnostics import configure_logging, redact_sensitive_text
from ..core.events import EventBus
from ..services.runtime import create_runtime
from .main_window import MainWindow


def default_settings_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "FR24Collector" / "config" / "settings.json"
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "fr24-collector" / "settings.json"


def run_gui(
    *,
    settings_path: str | Path | None = None,
    application_core=None,
    event_bus: EventBus | None = None,
    flight_repository=None,
    aircraft_repository=None,
    track_repository=None,
    argv: list[str] | None = None,
    smoke_test_seconds: int | None = None,
) -> int:
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:  # pragma: no cover - optional desktop dependency
        raise RuntimeError(
            "Install requirements-gui.txt to run the FR24 Collector desktop interface"
        ) from exc

    if smoke_test_seconds is not None and (
        isinstance(smoke_test_seconds, bool)
        or not isinstance(smoke_test_seconds, int)
        or not 1 <= smoke_test_seconds <= 60
    ):
        raise ValueError("smoke_test_seconds must be an integer between 1 and 60")
    path = Path(settings_path) if settings_path is not None else default_settings_path()
    logger = configure_logging(path.parent.parent / "logs")
    logger.info("Starting FR24 Collector GUI")
    settings = load_settings(path)
    if not settings.get("fr24", {}).get("har_path"):
        candidates = (
            Path(sys.executable).resolve().parent / "www.flightradar24.com.har",
            Path.cwd() / "www.flightradar24.com.har",
            Path(__file__).resolve().parents[2] / "www.flightradar24.com.har",
        )
        detected_har = next((candidate for candidate in candidates if candidate.is_file()), None)
        if detected_har is not None:
            settings.setdefault("fr24", {})["har_path"] = str(detected_har)
            save_settings(path, settings)
            logger.info("Detected local HAR template")
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("FR24 Collector")
    app.setOrganizationName("FR24 Collector")
    bus = event_bus or EventBus()
    runtime = None
    startup_error = None
    if application_core is None and settings.get("fr24", {}).get("har_path") and settings.get("radar", {}).get("areas"):
        try:
            runtime = create_runtime(path, event_bus=bus)
            logger.info("Collector runtime initialized")
        except Exception as exc:
            startup_error = redact_sensitive_text(str(exc))
            logger.exception("Collector runtime initialization failed")
    window = MainWindow(
        settings=settings,
        settings_path=path,
        event_bus=bus,
        application_core=application_core,
        runtime=runtime,
        runtime_factory=create_runtime,
        flight_repository=flight_repository,
        aircraft_repository=aircraft_repository,
        track_repository=track_repository,
    )
    if startup_error:
        window.statusBar().showMessage(f"Runtime не запущен: {startup_error}")
    window.show()
    if smoke_test_seconds is not None:
        QTimer.singleShot(smoke_test_seconds * 1000, window.close)
    result = app.exec()
    logger.info("FR24 Collector GUI stopped with exit code %s", result)
    return result


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="FR24 Collector desktop application")
    parser.add_argument("--settings", help="Path to the local JSON settings file")
    parser.add_argument(
        "--smoke-test-seconds",
        type=int,
        help="Open the GUI for a short smoke test, then close it automatically (1..60)",
    )
    args = parser.parse_args(argv)
    return run_gui(
        settings_path=args.settings,
        smoke_test_seconds=args.smoke_test_seconds,
        argv=[sys.argv[0]],
    )


if __name__ == "__main__":
    raise SystemExit(main())
