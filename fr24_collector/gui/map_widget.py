"""Optional PySide6/QtWebEngine Leaflet widget with a Qt WebChannel bridge."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .map_html import build_map_html, DEFAULT_ATTRIBUTION, DEFAULT_TILE_URL


try:
    from PySide6.QtCore import QObject, QUrl, Signal, Slot
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QVBoxLayout, QWidget
except ImportError as exc:  # pragma: no cover - depends on optional desktop extra
    _QT_IMPORT_ERROR = exc

    class MapWidget:  # type: ignore[no-redef]
        def __init__(self, *args, **kwargs):
            raise RuntimeError(
                "FR24 Collector GUI requires PySide6 with QtWebEngine and QtWebChannel"
            ) from _QT_IMPORT_ERROR
else:
    class _MapBridge(QObject):
        flightSelected = Signal(str, str)
        airportSelected = Signal(int)
        viewChanged = Signal(float, float, int)
        initialized = Signal()

        @Slot()
        def mapReady(self) -> None:
            self.initialized.emit()

        @Slot(str, str)
        def selectFlight(self, fr24_id: str, payload_json: str) -> None:
            self.flightSelected.emit(str(fr24_id), str(payload_json))

        @Slot(int)
        def selectAirport(self, catalog_index: int) -> None:
            self.airportSelected.emit(int(catalog_index))

        @Slot(float, float, int)
        def updateView(self, latitude: float, longitude: float, zoom: int) -> None:
            self.viewChanged.emit(float(latitude), float(longitude), int(zoom))


    class MapWidget(QWidget):
        flightSelected = Signal(str, str)
        airportSelected = Signal(int)
        mapReady = Signal()

        def __init__(
            self,
            *,
            tile_url: str = DEFAULT_TILE_URL,
            attribution: str = DEFAULT_ATTRIBUTION,
            center: tuple[float, float] = (40.0, 50.0),
            zoom: int = 5,
            max_zoom: int = 19,
            cache_directory: str | Path | None = None,
            cache_limit_mb: int = 512,
            user_agent: str = "FR24Collector/0.1.0 (desktop map)",
            parent=None,
        ) -> None:
            super().__init__(parent)
            if not 32 <= cache_limit_mb <= 4096:
                raise ValueError("Map cache limit must be between 32 and 4096 MB")
            self._ready = False
            self._tile_url = tile_url
            self._attribution = attribution
            self._center = center
            self._zoom = zoom
            self._max_zoom = max_zoom
            self._pending_flights: list[dict[str, Any]] = []
            self._pending_airports: list[dict[str, Any]] = []
            self._pending_track: list[dict[str, Any]] | None = None
            self._pending_center: tuple[float, float, int] | None = None
            self._profile = QWebEngineProfile("FR24CollectorMap", self)
            if cache_directory is not None:
                cache_path = Path(cache_directory)
                cache_path.mkdir(parents=True, exist_ok=True)
                self._profile.setPersistentStoragePath(str(cache_path / "storage"))
                self._profile.setCachePath(str(cache_path / "http-cache"))
            self._profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
            self._profile.setHttpCacheMaximumSize(cache_limit_mb * 1024 * 1024)
            self._profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
            )
            self._profile.setHttpUserAgent(user_agent)

            self._page = QWebEnginePage(self._profile, self)
            self._page.settings().setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,
                True,
            )
            self._channel = QWebChannel(self._page)
            self._bridge = _MapBridge(self)
            self._bridge.flightSelected.connect(self.flightSelected.emit)
            self._bridge.airportSelected.connect(self.airportSelected.emit)
            self._bridge.viewChanged.connect(self._on_view_changed)
            self._bridge.initialized.connect(self._on_map_ready)
            self._channel.registerObject("bridge", self._bridge)
            self._page.setWebChannel(self._channel)

            self.view = QWebEngineView(self)
            self.view.setPage(self._page)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.view)
            self.view.loadFinished.connect(self._on_load_finished)
            self.view.setHtml(
                build_map_html(
                    tile_url=tile_url,
                    attribution=attribution,
                    center=center,
                    zoom=zoom,
                ),
                QUrl("https://fr24-collector.local/"),
            )

        def _on_load_finished(self, ok: bool) -> None:
            # loadFinished only means the HTML document loaded. Do not mark the
            # map ready here: the WebChannel handshake may complete before or
            # after this signal. _on_map_ready is the sole success path.
            if not ok:
                self._ready = False

        def _on_map_ready(self) -> None:
            self._ready = True
            self.mapReady.emit()
            if self._pending_flights:
                self.update_flights(self._pending_flights)
            if self._pending_airports:
                self.set_airports(self._pending_airports)
            if self._pending_track is not None:
                self.set_track(self._pending_track)
            if self._pending_center is not None:
                pending_center = self._pending_center
                self._pending_center = None
                self.center_on_coordinates(*pending_center)

        def _run_js(self, expression: str) -> None:
            if self._ready:
                self._page.runJavaScript(expression)

        @Slot(float, float, int)
        def _on_view_changed(self, latitude: float, longitude: float, zoom: int) -> None:
            self._center = (float(latitude), float(longitude))
            self._zoom = int(zoom)

        def update_flights(self, flights: list[dict[str, Any]]) -> None:
            self._pending_flights = list(flights)
            payload = json.dumps(self._pending_flights, ensure_ascii=False, allow_nan=False)
            self._run_js(f"window.fr24Map.updateFlights({payload});")

        def set_airports(self, airports: list[dict[str, Any]]) -> None:
            self._pending_airports = list(airports)
            payload = json.dumps(self._pending_airports, ensure_ascii=False, allow_nan=False)
            self._run_js(f"window.fr24Map.setAirports({payload});")

        def center_on_flight(self, fr24_id: str, zoom: int = 8) -> None:
            identifier = json.dumps(str(fr24_id))
            self._run_js(f"window.fr24Map.centerOnFlight({identifier}, {int(zoom)});")

        def set_track(self, points: list[dict[str, Any]]) -> None:
            self._pending_track = list(points)
            payload = json.dumps(self._pending_track, ensure_ascii=False, allow_nan=False)
            self._run_js(f"window.fr24Map.setTrack({payload});")

        def clear_track(self) -> None:
            self._pending_track = []
            self._run_js("window.fr24Map.clearTrack();")

        def center_on_coordinates(
            self,
            latitude: float,
            longitude: float,
            zoom: int = 8,
        ) -> None:
            latitude = float(latitude)
            longitude = float(longitude)
            if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
                raise ValueError("Map center is outside geographic bounds")
            if isinstance(zoom, bool) or not isinstance(zoom, int) or not 1 <= zoom <= self._max_zoom:
                raise ValueError("Map zoom is outside allowed range")
            self._center = (latitude, longitude)
            self._zoom = zoom
            if not self._ready:
                self._pending_center = (latitude, longitude, zoom)
            self._run_js(
                f"window.fr24Map.centerOnCoordinates({latitude:.7f}, {longitude:.7f}, {zoom});"
            )

        def set_cache_limit(self, cache_limit_mb: int) -> None:
            if not 32 <= cache_limit_mb <= 4096:
                raise ValueError("Map cache limit must be between 32 and 4096 MB")
            self._profile.setHttpCacheMaximumSize(cache_limit_mb * 1024 * 1024)

        def set_provider(
            self,
            *,
            tile_url: str,
            attribution: str,
            max_zoom: int = 19,
        ) -> None:
            self._tile_url = tile_url
            self._attribution = attribution
            self._max_zoom = max_zoom
            self._ready = False
            self.view.setHtml(
                build_map_html(
                    tile_url=self._tile_url,
                    attribution=self._attribution,
                    center=self._center,
                    zoom=self._zoom,
                    max_zoom=self._max_zoom,
                ),
                QUrl("https://fr24-collector.local/"),
            )

        def remove_flight(self, fr24_id: str) -> None:
            identifier = json.dumps(str(fr24_id))
            self._run_js(f"window.fr24Map.removeFlight({identifier});")
