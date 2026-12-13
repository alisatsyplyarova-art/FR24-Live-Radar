"""Desktop application entry point."""
from __future__ import annotations

import os
from pathlib import Path
import sys

from ..config.settings import load_settings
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
) -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:  # pragma: no cover - optional desktop dependency
        raise RuntimeError(
            "Install requirements-gui.txt to run the FR24 Collector desktop interface"
        ) from exc

    path = Path(settings_path) if settings_path is not None else default_settings_path()
    settings = load_settings(path)
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("FR24 Collector")
    app.setOrganizationName("FR24 Collector")
    bus = event_bus or EventBus()
    runtime = None
    startup_error = None
    if application_core is None and settings.get("fr24", {}).get("har_path") and settings.get("radar", {}).get("areas"):
        try:
            runtime = create_runtime(path, event_bus=bus)
        except Exception as exc:
            startup_error = str(exc)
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
    return app.exec()


def main() -> int:
    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
