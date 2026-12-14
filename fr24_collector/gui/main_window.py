"""New FR24 Collector desktop interface."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config.settings import save_settings
from ..airports import load_airports, download_russian_airports
from .. import __version__
from ..core.events import EventBus
from ..archive.retention import TrackRetentionPolicy
from ..archive.capture_retention import RawCaptureRetentionPolicy
from ..services.analysis import build_analysis_snapshot
from ..network.areas import RadarArea
from .map_widget import MapWidget


def merge_flight_selection_payload(
    cached: dict[str, Any] | None,
    stored: dict[str, Any] | None,
    marker: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge cached, persisted and live marker values without losing real data.

    The persisted archive refreshes incomplete event-cache entries; the marker
    payload wins for fields that are newer in the currently displayed LiveFeed.
    """
    merged: dict[str, Any] = {}
    for source in (cached, stored, marker):
        if not isinstance(source, dict):
            continue
        merged.update({
            key: value for key, value in source.items()
            if value is not None and not (isinstance(value, str) and not value.strip())
        })
    return merged


try:
    from PySide6.QtCore import QDateTime, QObject, QRunnable, QThread, QThreadPool, QTimer, Qt, Signal, Slot
    from PySide6.QtWidgets import (
        QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDateTimeEdit, QDoubleSpinBox, QFileDialog,
        QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
        QMessageBox, QPushButton, QSpinBox, QSplitter, QTabWidget, QTableWidget,
        QTableWidgetItem,
        QVBoxLayout, QWidget,
    )
except ImportError as exc:  # pragma: no cover - optional desktop dependency
    _QT_IMPORT_ERROR = exc

    class MainWindow:  # type: ignore[no-redef]
        def __init__(self, *args, **kwargs):
            raise RuntimeError("FR24 Collector GUI requires PySide6") from _QT_IMPORT_ERROR
else:
    class _EventRelay(QObject):
        received = Signal(object)


    class _TaskSignals(QObject):
        completed = Signal(object)
        failed = Signal(str)


    class _BackgroundTask(QRunnable):
        def __init__(self, callback):
            super().__init__()
            self.callback = callback
            self.signals = _TaskSignals()

        def run(self):
            try:
                result = self.callback()
            except Exception as exc:
                self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
            else:
                self.signals.completed.emit(result)


    class MainWindow(QMainWindow):
        def __init__(
            self,
            *,
            settings: dict[str, Any],
            settings_path: str | Path,
            event_bus: EventBus,
            application_core=None,
            runtime=None,
            runtime_factory=None,
            flight_repository=None,
            aircraft_repository=None,
            track_repository=None,
            parent=None,
        ) -> None:
            super().__init__(parent)
            self.settings = json.loads(json.dumps(settings))
            self.settings_path = Path(settings_path)
            self.event_bus = event_bus
            self.runtime = runtime
            self.application_core = runtime.application_core if runtime is not None else application_core
            self.runtime_factory = runtime_factory
            self.flight_repository = runtime.flight_repository if runtime is not None else flight_repository
            self.aircraft_repository = runtime.aircraft_repository if runtime is not None else aircraft_repository
            self.track_repository = runtime.track_repository if runtime is not None else track_repository
            self._flights: dict[str, dict[str, Any]] = {}
            self._aircrafts: dict[str, dict[str, Any]] = {}
            self._selected_flight_id: str | None = None
            self._retention_busy = False
            self._retention_worker = None
            self._backup_busy = False
            self._backup_worker = None
            self._last_retention_preview = None
            self._history_points = []
            self._history_play_index = 0
            self._analysis_busy = False
            self._analysis_worker = None
            self.airport_catalog_path = self.settings_path.parent / "airport-catalog-russia.json"
            self._airport_catalog = load_airports(self.airport_catalog_path)
            self._radar_areas = list(self.settings.get("radar", {}).get("areas", []))
            self._relay = _EventRelay(self)
            self._relay.received.connect(self._on_event)
            self._unsubscribe = self.event_bus.subscribe("*", self._relay.received.emit)

            self.setWindowTitle(f"FR24 Collector v{__version__}")
            self.resize(1500, 900)
            self.tabs = QTabWidget(self)
            self.setCentralWidget(self.tabs)
            self._build_radar_tab()
            self._build_flights_tab()
            self._build_aircraft_tab()
            self._build_history_tab()
            self._build_analysis_tab()
            self._build_settings_tab()
            self._load_initial_archive()
            self.live_map_timer = QTimer(self)
            self.live_map_timer.setInterval(15000)
            self.live_map_timer.timeout.connect(self._refresh_live_map)
            self.live_map_timer.start()
            self.statusBar().showMessage("Сборщик остановлен")
            if self.application_core is None:
                self._set_runtime_status("LiveFeed не подключён: укажите HAR в Настройки, выберите аэропорт и нажмите «Запустить сбор»")
            else:
                self.start_button.setEnabled(True)
                self.stop_button.setEnabled(False)

        def _load_initial_archive(self) -> None:
            if self.flight_repository is not None:
                try:
                    for flight in self.flight_repository.list_all():
                        self._flights[flight.fr24_id] = self._flight_payload(flight)
                    self._refresh_flight_views()
                    self._refresh_history_flights()
                except Exception as exc:
                    self.statusBar().showMessage(f"Ошибка чтения архива рейсов: {exc}")
            if self.aircraft_repository is not None:
                try:
                    for aircraft in self.aircraft_repository.list_all():
                        self._aircrafts[aircraft.icao24] = {
                            "registration": aircraft.registration.value if aircraft.registration else None,
                            "aircraft_type": aircraft.aircraft_type.value if aircraft.aircraft_type else None,
                            "aircraft_description": aircraft.description.value if aircraft.description else None,
                            "country_of_reg": aircraft.country_of_reg.value if aircraft.country_of_reg else None,
                            "last_seen": aircraft.last_seen.isoformat() if aircraft.last_seen else None,
                            "flight_ids": sorted(aircraft.flight_ids),
                        }
                    self._refresh_aircraft_view()
                except Exception as exc:
                    self.statusBar().showMessage(f"Ошибка чтения архива самолётов: {exc}")

        def _build_radar_tab(self) -> None:
            tab = QWidget()
            outer = QVBoxLayout(tab)
            controls = QHBoxLayout()
            self.start_button = QPushButton("Запустить сбор")
            self.stop_button = QPushButton("Остановить")
            self.start_button.setEnabled(self.application_core is not None)
            self.stop_button.setEnabled(False)
            self.start_button.clicked.connect(self._start_collection)
            self.stop_button.clicked.connect(self._stop_collection)
            controls.addWidget(self.start_button)
            controls.addWidget(self.stop_button)
            self.api_status_label = QLabel("API: проверка…")
            self.api_status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            controls.addWidget(self.api_status_label)
            controls.addStretch(1)
            outer.addLayout(controls)
            self._update_api_status()

            airport_row = QHBoxLayout()
            self.airport_combo = QComboBox()
            self.airport_combo.setEditable(True)
            self.airport_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.airport_combo.setMinimumWidth(320)
            self.airport_combo.setPlaceholderText("Поиск аэропорта или города: Баку, JFK, UBBB…")
            completer = QCompleter(self.airport_combo.model(), self.airport_combo)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
            self.airport_combo.setCompleter(completer)
            self.airport_combo.lineEdit().textEdited.connect(lambda text: (completer.setCompletionPrefix(text), completer.complete()))
            self.airport_combo.activated.connect(self._select_radar_airport)
            airport_row.addWidget(QLabel("Аэропорт / город"))
            airport_row.addWidget(self.airport_combo, 1)
            self.airport_apply_button = QPushButton("Выбрать и центрировать")
            self.airport_apply_button.clicked.connect(self._apply_selected_airport)
            airport_row.addWidget(self.airport_apply_button)
            self.airport_refresh_button = QPushButton("Обновить каталог")
            self.airport_refresh_button.clicked.connect(self._refresh_airport_catalog)
            airport_row.addWidget(self.airport_refresh_button)
            outer.addLayout(airport_row)
            self._populate_airport_combo()

            coordinate_row = QHBoxLayout()
            map_settings = self.settings.get("map", {})
            self.radar_latitude = QDoubleSpinBox()
            self.radar_latitude.setRange(-90, 90)
            self.radar_latitude.setDecimals(5)
            self.radar_latitude.setValue(float(map_settings.get("center", [40.0, 50.0])[0]))
            self.radar_longitude = QDoubleSpinBox()
            self.radar_longitude.setRange(-180, 180)
            self.radar_longitude.setDecimals(5)
            self.radar_longitude.setValue(float(map_settings.get("center", [40.0, 50.0])[1]))
            self.radar_zoom = QSpinBox()
            self.radar_zoom.setRange(1, int(map_settings.get("max_zoom", 19)))
            self.radar_zoom.setValue(int(map_settings.get("zoom", 5)))
            coordinate_row.addWidget(QLabel("Широта"))
            coordinate_row.addWidget(self.radar_latitude)
            coordinate_row.addWidget(QLabel("Долгота"))
            coordinate_row.addWidget(self.radar_longitude)
            coordinate_row.addWidget(QLabel("Масштаб"))
            coordinate_row.addWidget(self.radar_zoom)
            self.center_map_button = QPushButton("Перейти к координатам")
            self.center_map_button.clicked.connect(self._center_map_from_inputs)
            coordinate_row.addWidget(self.center_map_button)
            outer.addLayout(coordinate_row)

            splitter = QSplitter(Qt.Orientation.Horizontal, tab)
            radar_list = QWidget()
            radar_list_layout = QVBoxLayout(radar_list)
            radar_list_layout.setContentsMargins(0, 0, 0, 0)
            self.radar_search = QLineEdit()
            self.radar_search.setPlaceholderText("Поиск на радаре: позывной, рейс, ICAO24, регистрация, аэропорт…")
            self.radar_search.textChanged.connect(self._refresh_flight_views)
            radar_list_layout.addWidget(self.radar_search)
            self.radar_table = self._new_flight_table()
            self.radar_table.setSortingEnabled(True)
            self.radar_table.itemSelectionChanged.connect(self._on_table_selection)
            radar_list_layout.addWidget(self.radar_table, 1)
            splitter.addWidget(radar_list)

            map_settings = self.settings.get("map", {})
            cache_dir = self.settings_path.parent / "map-cache"
            self.map_widget = MapWidget(
                tile_url=map_settings.get("tile_url", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
                attribution=map_settings.get("attribution", "© OpenStreetMap contributors"),
                center=tuple(map_settings.get("center", (40.0, 50.0))),
                zoom=int(map_settings.get("zoom", 5)),
                max_zoom=int(map_settings.get("max_zoom", 19)),
                cache_directory=cache_dir,
                cache_limit_mb=int(map_settings.get("tile_cache_limit_mb", 512)),
            )
            self.map_widget.flightSelected.connect(self._select_flight)
            self.map_widget.airportSelected.connect(self._select_airport_by_index)
            self.map_widget.mapReady.connect(self._show_airports_on_map)
            splitter.addWidget(self.map_widget)

            details = QWidget()
            self.details_form = QFormLayout(details)
            self.detail_labels: dict[str, QLabel] = {}
            for key, label in (
                ("fr24_id", "FR24 ID"), ("icao24", "ICAO24"),
                ("callsign", "Позывной"), ("flight_number", "Номер рейса"),
                ("registration", "Регистрация"), ("aircraft_type", "Тип"),
                ("route", "Маршрут"), ("altitude", "Высота, ft"),
                ("speed", "Скорость, kt"), ("track", "Курс"),
                ("vertical_speed", "Вертикальная скорость, ft/min"),
                ("squawk", "Squawk"), ("on_ground", "На земле"),
                ("country_of_reg", "Страна регистрации"),
                ("airline", "Авиакомпания"),
                ("origin_city", "Город вылета"),
                ("destination_city", "Город прилёта"),
                ("aircraft_description", "Описание самолёта"),
                ("flight_count", "Связанных рейсов"),
                ("last_seen", "Последнее обновление"),
            ):
                value = QLabel("—")
                value.setTextFormat(Qt.TextFormat.PlainText)
                value.setWordWrap(True)
                self.detail_labels[key] = value
                self.details_form.addRow(label, value)
            splitter.addWidget(details)
            splitter.setSizes([300, 850, 350])
            outer.addWidget(splitter, 1)
            self.tabs.addTab(tab, "Радар")

        def _new_flight_table(self) -> QTableWidget:
            table = QTableWidget(0, 5)
            table.setHorizontalHeaderLabels(["Позывной", "Рейс", "Высота", "Скорость", "ICAO24"])
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.verticalHeader().setVisible(False)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            return table

        def _build_flights_tab(self) -> None:
            tab = QWidget()
            layout = QVBoxLayout(tab)
            self.flights_search = QLineEdit()
            self.flights_search.setPlaceholderText(
                "Поиск FR24 ID / callsign / номер рейса / ICAO24 / регистрация / тип / аэропорт"
            )
            self.flights_search.textChanged.connect(self._refresh_flight_views)
            layout.addWidget(self.flights_search)
            self.flights_table = self._new_flight_table()
            self.flights_table.setSortingEnabled(True)
            self.flights_table.itemSelectionChanged.connect(self._on_flights_tab_selection)
            layout.addWidget(self.flights_table)
            self.tabs.addTab(tab, "Рейсы")

        def _build_aircraft_tab(self) -> None:
            tab = QWidget()
            layout = QVBoxLayout(tab)
            self.aircraft_search = QLineEdit()
            self.aircraft_search.setPlaceholderText("Поиск ICAO24 / регистрация / тип / FR24 ID")
            self.aircraft_search.textChanged.connect(self._refresh_aircraft_view)
            layout.addWidget(self.aircraft_search)
            self.aircraft_table = QTableWidget(0, 4)
            self.aircraft_table.setHorizontalHeaderLabels(["ICAO24", "Регистрация", "Тип", "Рейсов"])
            self.aircraft_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.aircraft_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.aircraft_table.setSortingEnabled(True)
            self.aircraft_table.itemSelectionChanged.connect(self._on_aircraft_table_selection)
            layout.addWidget(self.aircraft_table)
            self.tabs.addTab(tab, "Самолёты")

        def _build_placeholder_tab(self, title: str, message: str) -> None:
            tab = QWidget()
            layout = QVBoxLayout(tab)
            label = QLabel(message)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            layout.addWidget(label)
            self.tabs.addTab(tab, title)

        def _build_analysis_tab(self) -> None:
            tab = QWidget()
            layout = QVBoxLayout(tab)
            controls = QHBoxLayout()
            self.analysis_refresh_button = QPushButton("Обновить анализ архива")
            self.analysis_refresh_button.setEnabled(self.runtime is not None)
            self.analysis_refresh_button.clicked.connect(self._refresh_analysis)
            self.analysis_status = QLabel("Анализ использует только локальный архив; дополнительные FR24-запросы не выполняются.")
            controls.addWidget(self.analysis_refresh_button)
            controls.addWidget(self.analysis_status, 1)
            layout.addLayout(controls)

            self.analysis_summary_table = QTableWidget(0, 2)
            self.analysis_summary_table.setHorizontalHeaderLabels(["Показатель", "Значение"])
            self.analysis_summary_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.analysis_summary_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            layout.addWidget(self.analysis_summary_table, 1)

            self.analysis_breakdown_table = QTableWidget(0, 3)
            self.analysis_breakdown_table.setHorizontalHeaderLabels(["Категория", "Значение", "Количество"])
            self.analysis_breakdown_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.analysis_breakdown_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            layout.addWidget(self.analysis_breakdown_table, 2)
            self.tabs.addTab(tab, "Анализ")

        def _refresh_analysis(self) -> None:
            if self._analysis_busy:
                return
            if (
                self.flight_repository is None
                or self.aircraft_repository is None
                or self.track_repository is None
            ):
                self.analysis_status.setText("Архив недоступен: сначала настройте runtime.")
                return
            self._analysis_busy = True
            self.analysis_refresh_button.setEnabled(False)
            self.analysis_status.setText("Чтение локального архива…")
            flights = self.flight_repository
            aircraft = self.aircraft_repository
            tracks = self.track_repository
            worker = _BackgroundTask(
                lambda: build_analysis_snapshot(flights, aircraft, tracks)
            )
            worker.signals.completed.connect(self._analysis_completed)
            worker.signals.failed.connect(self._analysis_failed)
            self._analysis_worker = worker
            QThreadPool.globalInstance().start(worker)

        def _analysis_completed(self, snapshot) -> None:
            self._analysis_busy = False
            self.analysis_refresh_button.setEnabled(self.runtime is not None)
            total = snapshot.flight_count

            def coverage(value: int) -> str:
                return f"{value}/{total} ({value / total:.1%})" if total else "0/0"

            summary = [
                ("Рейсы", snapshot.flight_count),
                ("Самолёты", snapshot.aircraft_count),
                ("Точек трека", snapshot.track_point_count),
                ("Активные рейсы", snapshot.active_flight_count),
                ("Завершённые рейсы", snapshot.completed_flight_count),
                ("Рейсы с ICAO24", coverage(snapshot.flights_with_icao24)),
                ("Рейсы с регистрацией", coverage(snapshot.flights_with_registration)),
                ("Рейсы с типом самолёта", coverage(snapshot.flights_with_aircraft_type)),
                ("Рейсы с маршрутом", coverage(snapshot.flights_with_route)),
                ("Средняя высота, ft", round(snapshot.average_altitude_ft, 1) if snapshot.average_altitude_ft is not None else "—"),
                ("Средняя скорость, kt", round(snapshot.average_ground_speed_kt, 1) if snapshot.average_ground_speed_kt is not None else "—"),
            ]
            self.analysis_summary_table.setRowCount(len(summary))
            for row, (label, value) in enumerate(summary):
                self.analysis_summary_table.setItem(row, 0, QTableWidgetItem(str(label)))
                self.analysis_summary_table.setItem(row, 1, QTableWidgetItem(str(value)))

            breakdown = []
            for category, items in (
                ("Статус", snapshot.statuses),
                ("Источник трека", snapshot.track_sources),
                ("Аэропорт отправления", snapshot.origins[:10]),
                ("Аэропорт назначения", snapshot.destinations[:10]),
                ("Маршрут", snapshot.routes[:10]),
            ):
                breakdown.extend((category, name, count) for name, count in items)
            self.analysis_breakdown_table.setRowCount(len(breakdown))
            for row, (category, name, count) in enumerate(breakdown):
                self.analysis_breakdown_table.setItem(row, 0, QTableWidgetItem(str(category)))
                self.analysis_breakdown_table.setItem(row, 1, QTableWidgetItem(str(name)))
                self.analysis_breakdown_table.setItem(row, 2, QTableWidgetItem(str(count)))
            self.analysis_status.setText("Анализ завершён. Использованы только локальные файлы.")
            self.statusBar().showMessage("Анализ архива обновлён", 5000)

        def _analysis_failed(self, message: str) -> None:
            self._analysis_busy = False
            self.analysis_refresh_button.setEnabled(self.runtime is not None)
            self.analysis_status.setText(f"Ошибка анализа: {message}")
            QMessageBox.warning(self, "Анализ архива", message)

        def _build_history_tab(self) -> None:
            tab = QWidget()
            layout = QVBoxLayout(tab)
            filters = QHBoxLayout()
            self.history_flight_combo = QComboBox()
            self.history_from = QDateTimeEdit(QDateTime.currentDateTimeUtc().addDays(-7))
            self.history_from.setCalendarPopup(True)
            self.history_from.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
            self.history_to = QDateTimeEdit(QDateTime.currentDateTimeUtc())
            self.history_to.setCalendarPopup(True)
            self.history_to.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
            self.history_load_button = QPushButton("Загрузить трек")
            self.history_load_button.clicked.connect(self._load_history_track)
            filters.addWidget(QLabel("Рейс"))
            filters.addWidget(self.history_flight_combo, 2)
            filters.addWidget(QLabel("С UTC"))
            filters.addWidget(self.history_from)
            filters.addWidget(QLabel("По UTC"))
            filters.addWidget(self.history_to)
            filters.addWidget(self.history_load_button)
            layout.addLayout(filters)

            controls = QHBoxLayout()
            self.history_play_button = QPushButton("Воспроизвести")
            self.history_play_button.clicked.connect(self._toggle_history_playback)
            self.history_speed_combo = QComboBox()
            for speed in (1, 2, 5, 10, 30):
                self.history_speed_combo.addItem(f"{speed}x", speed)
            self.history_speed_combo.currentIndexChanged.connect(self._history_speed_changed)
            self.history_map_button = QPushButton("Показать на карте радара")
            self.history_map_button.clicked.connect(self._show_history_on_radar)
            self.history_export_csv_button = QPushButton("CSV")
            self.history_export_json_button = QPushButton("JSON")
            self.history_export_geojson_button = QPushButton("GeoJSON")
            self.history_export_csv_button.clicked.connect(lambda: self._export_history("csv"))
            self.history_export_json_button.clicked.connect(lambda: self._export_history("json"))
            self.history_export_geojson_button.clicked.connect(lambda: self._export_history("geojson"))
            controls.addWidget(self.history_play_button)
            controls.addWidget(QLabel("Скорость"))
            controls.addWidget(self.history_speed_combo)
            controls.addWidget(self.history_map_button)
            controls.addStretch(1)
            controls.addWidget(QLabel("Экспорт:"))
            controls.addWidget(self.history_export_csv_button)
            controls.addWidget(self.history_export_json_button)
            controls.addWidget(self.history_export_geojson_button)
            layout.addLayout(controls)

            self.history_table = QTableWidget(0, 8)
            self.history_table.setHorizontalHeaderLabels([
                "Время UTC", "Широта", "Долгота", "Высота ft",
                "Скорость kt", "Курс", "Вертикальная скорость", "Источник",
            ])
            self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            layout.addWidget(self.history_table, 1)
            self.history_status = QLabel("Выберите рейс и загрузите историю трека.")
            layout.addWidget(self.history_status)
            self.history_timer = QTimer(self)
            self.history_timer.timeout.connect(self._history_playback_tick)
            self.tabs.addTab(tab, "История")
            self._refresh_history_flights()

        def _refresh_history_flights(self) -> None:
            if not hasattr(self, "history_flight_combo"):
                return
            selected = self.history_flight_combo.currentData()
            self.history_flight_combo.blockSignals(True)
            self.history_flight_combo.clear()
            for fr24_id, item in sorted(self._flights.items()):
                label = " | ".join(
                    str(value) for value in (item.get("callsign"), item.get("flight_number"), fr24_id)
                    if value
                )
                self.history_flight_combo.addItem(label or fr24_id, fr24_id)
            index = self.history_flight_combo.findData(selected) if selected else -1
            if index >= 0:
                self.history_flight_combo.setCurrentIndex(index)
            self.history_flight_combo.blockSignals(False)

        def _load_history_track(self) -> None:
            if self.track_repository is None:
                self.history_status.setText("Архив треков недоступен.")
                return
            fr24_id = self.history_flight_combo.currentData()
            if not fr24_id:
                self.history_status.setText("Нет доступных рейсов.")
                return
            start = datetime.fromtimestamp(self.history_from.dateTime().toSecsSinceEpoch(), timezone.utc)
            end = datetime.fromtimestamp(self.history_to.dateTime().toSecsSinceEpoch(), timezone.utc)
            if end < start:
                QMessageBox.warning(self, "История трека", "Конец периода раньше начала.")
                return
            try:
                points = self.track_repository.list(str(fr24_id))
            except Exception as exc:
                QMessageBox.warning(self, "История трека", str(exc))
                return
            self._history_points = [
                point for point in points
                if start <= point.timestamp <= end
            ]
            self._history_points.sort(key=lambda point: point.timestamp)
            self._history_play_index = 0
            self.history_timer.stop()
            self.history_play_button.setText("Воспроизвести")
            self._fill_history_table()
            self.history_status.setText(
                f"FR24 ID {fr24_id}: точек {len(self._history_points)} "
                f"за выбранный период (UTC)."
            )

        def _fill_history_table(self) -> None:
            self.history_table.setRowCount(len(self._history_points))
            for row, point in enumerate(self._history_points):
                values = (
                    point.timestamp.isoformat(),
                    f"{point.latitude:.5f}",
                    f"{point.longitude:.5f}",
                    point.altitude_ft if point.altitude_ft is not None else "—",
                    point.ground_speed_kt if point.ground_speed_kt is not None else "—",
                    point.track_deg if point.track_deg is not None else "—",
                    point.vertical_speed_fpm if point.vertical_speed_fpm is not None else "—",
                    point.source.value,
                )
                for column, value in enumerate(values):
                    self.history_table.setItem(row, column, QTableWidgetItem(str(value)))

        def _show_history_on_radar(self) -> None:
            if not self._history_points:
                return
            fr24_id = self.history_flight_combo.currentData()
            self.map_widget.set_track([
                {"latitude": point.latitude, "longitude": point.longitude}
                for point in self._history_points
            ])
            if fr24_id:
                self._selected_flight_id = str(fr24_id)
            first = self._history_points[0]
            self.map_widget.center_on_coordinates(first.latitude, first.longitude)
            self.tabs.setCurrentIndex(0)

        def _toggle_history_playback(self) -> None:
            if not self._history_points:
                self._load_history_track()
            if not self._history_points:
                return
            if self.history_timer.isActive():
                self.history_timer.stop()
                self.history_play_button.setText("Продолжить")
                return
            if self._history_play_index >= len(self._history_points):
                self._history_play_index = 0
            self.history_timer.start(max(33, int(1000 / self.history_speed_combo.currentData())))
            self.history_play_button.setText("Пауза")

        def _history_speed_changed(self, _index: int) -> None:
            if self.history_timer.isActive():
                self.history_timer.setInterval(max(33, int(1000 / self.history_speed_combo.currentData())))

        def _history_playback_tick(self) -> None:
            if self._history_play_index >= len(self._history_points):
                self.history_timer.stop()
                self.history_play_button.setText("Воспроизвести")
                return
            point = self._history_points[self._history_play_index]
            self._history_play_index += 1
            self.history_table.selectRow(self._history_play_index - 1)
            self.map_widget.set_track([
                {"latitude": item.latitude, "longitude": item.longitude}
                for item in self._history_points[:self._history_play_index]
            ])
            self.map_widget.center_on_coordinates(point.latitude, point.longitude)
            if self._history_play_index >= len(self._history_points):
                self.history_timer.stop()
                self.history_play_button.setText("Воспроизвести")

        def _export_history(self, file_type: str) -> None:
            if not self._history_points:
                QMessageBox.information(self, "Экспорт трека", "Сначала загрузите историю рейса.")
                return
            fr24_id = str(self.history_flight_combo.currentData() or "track")
            suffix = {"csv": "CSV (*.csv)", "json": "JSON (*.json)", "geojson": "GeoJSON (*.geojson)"}[file_type]
            path, _ = QFileDialog.getSaveFileName(
                self, "Экспорт истории трека", f"track_{fr24_id}.{file_type}", suffix,
            )
            if not path:
                return
            records = [{
                "fr24_id": point.fr24_id,
                "timestamp": point.timestamp.isoformat(),
                "latitude": point.latitude,
                "longitude": point.longitude,
                "altitude_ft": point.altitude_ft,
                "ground_speed_kt": point.ground_speed_kt,
                "track_deg": point.track_deg,
                "vertical_speed_fpm": point.vertical_speed_fpm,
                "on_ground": point.on_ground,
                "source": point.source.value,
                "confidence": point.confidence.value,
            } for point in self._history_points]
            try:
                target = Path(path)
                if file_type == "csv":
                    with target.open("w", encoding="utf-8-sig", newline="") as stream:
                        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
                        writer.writeheader()
                        writer.writerows(records)
                elif file_type == "json":
                    target.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
                else:
                    coordinates = [
                        [point.longitude, point.latitude]
                        for point in self._history_points
                    ]
                    geometry = (
                        {"type": "Point", "coordinates": coordinates[0]}
                        if len(coordinates) == 1
                        else {"type": "LineString", "coordinates": coordinates}
                    )
                    geojson = {
                        "type": "FeatureCollection",
                        "features": [{
                            "type": "Feature",
                            "properties": {"fr24_id": fr24_id, "point_count": len(records)},
                            "geometry": geometry,
                        }],
                    }
                    target.write_text(json.dumps(geojson, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception as exc:
                QMessageBox.warning(self, "Экспорт трека", str(exc))
                return
            self.history_status.setText(f"Экспортировано: {path}")

        def _build_settings_tab(self) -> None:
            tab = QWidget()
            layout = QVBoxLayout(tab)
            form = QFormLayout()
            map_settings = self.settings.setdefault("map", {})
            self.map_provider = QComboBox()
            self.map_provider.addItem("OpenStreetMap Standard", "openstreetmap")
            self.map_provider.addItem("Пользовательский HTTPS tile provider", "custom")
            provider_index = self.map_provider.findData(map_settings.get("provider", "openstreetmap"))
            self.map_provider.setCurrentIndex(max(0, provider_index))
            self.tile_url = QLineEdit(map_settings.get("tile_url", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"))
            self.map_attribution = QLineEdit(map_settings.get("attribution", "© OpenStreetMap contributors"))
            self.tile_cache = QSpinBox()
            self.tile_cache.setRange(32, 4096)
            self.tile_cache.setSuffix(" MB")
            self.tile_cache.setValue(int(map_settings.get("tile_cache_limit_mb", 512)))
            self.max_zoom = QSpinBox()
            self.max_zoom.setRange(1, 22)
            self.max_zoom.setValue(int(map_settings.get("max_zoom", 19)))
            form.addRow("Провайдер карты", self.map_provider)
            form.addRow("Tile URL", self.tile_url)
            form.addRow("Атрибуция", self.map_attribution)
            form.addRow("Лимит кэша карты", self.tile_cache)
            form.addRow("Максимальный zoom", self.max_zoom)
            api_settings = self.settings.setdefault("api", {"enabled": True, "host": "0.0.0.0", "port": 8767})
            self.api_enabled = QCheckBox("Включить HTTP API Collector")
            self.api_enabled.setChecked(bool(api_settings.get("enabled", True)))
            self.api_host = QLineEdit(str(api_settings.get("host", "0.0.0.0")))
            self.api_port = QSpinBox()
            self.api_port.setRange(1, 65535)
            self.api_port.setValue(int(api_settings.get("port", 8767)))
            form.addRow("API Collector", self.api_enabled)
            form.addRow("API host (0.0.0.0 — все интерфейсы)", self.api_host)
            form.addRow("API port", self.api_port)
            layout.addLayout(form)

            card_settings = map_settings.get("flight_card_fields", {})
            card_group = QGroupBox("Подписи самолётов на карте")
            card_layout = QVBoxLayout(card_group)
            self.flight_card_checks = {}
            for field, label, default in (
                ("callsign", "Позывной", True),
                ("speed", "Скорость", True),
                ("altitude", "Высота", True),
                ("origin", "Пункт вылета", True),
                ("destination", "Пункт назначения", True),
                ("flight_number", "Номер рейса", False),
                ("aircraft_type", "Тип самолёта", False),
                ("registration", "Регистрация", False),
                ("icao24", "ICAO24", False),
            ):
                checkbox = QCheckBox(label)
                checkbox.setChecked(bool(card_settings.get(field, default)))
                self.flight_card_checks[field] = checkbox
                card_layout.addWidget(checkbox)
            layout.addWidget(card_group)

            fr24 = self.settings.setdefault("fr24", {})
            connection_form = QFormLayout()
            self.har_path = QLineEdit(fr24.get("har_path", ""))
            browse_row = QWidget()
            browse_layout = QHBoxLayout(browse_row)
            browse_layout.setContentsMargins(0, 0, 0, 0)
            browse_layout.addWidget(self.har_path, 1)
            browse_button = QPushButton("Обзор…")
            browse_button.clicked.connect(self._browse_har)
            browse_layout.addWidget(browse_button)
            connection_form.addRow("Локальный HAR-файл", browse_row)
            self.request_interval = QSpinBox()
            self.request_interval.setRange(1, 3600)
            self.request_interval.setSuffix(" сек")
            self.request_interval.setValue(int(fr24.get("livefeed_interval_seconds", 10)))
            self.min_request_interval = QDoubleSpinBox()
            self.min_request_interval.setRange(0.0, 60.0)
            self.min_request_interval.setDecimals(2)
            self.min_request_interval.setSuffix(" сек")
            self.min_request_interval.setValue(float(fr24.get("min_request_interval_seconds", 1.0)))
            self.request_timeout = QSpinBox()
            self.request_timeout.setRange(1, 300)
            self.request_timeout.setSuffix(" сек")
            self.request_timeout.setValue(int(fr24.get("timeout_seconds", 20)))
            connection_form.addRow("Интервал области по умолчанию", self.request_interval)
            connection_form.addRow("Минимальный интервал запросов", self.min_request_interval)
            connection_form.addRow("Таймаут запроса", self.request_timeout)
            layout.addWidget(QLabel("Подключение FR24"))
            layout.addLayout(connection_form)

            radar = self.settings.setdefault("radar", {})
            self._radar_areas = list(radar.get("areas", []))
            area_form = QFormLayout()
            self.area_id = QLineEdit("radar-1")
            self.area_name = QLineEdit("Основная область")
            self.area_latitude = QDoubleSpinBox()
            self.area_latitude.setRange(-90, 90)
            self.area_latitude.setDecimals(5)
            self.area_latitude.setValue(40.0)
            self.area_longitude = QDoubleSpinBox()
            self.area_longitude.setRange(-180, 180)
            self.area_longitude.setDecimals(5)
            self.area_longitude.setValue(50.0)
            self.area_radius = QDoubleSpinBox()
            self.area_radius.setRange(1, 20000)
            self.area_radius.setDecimals(1)
            self.area_radius.setValue(100.0)
            self.area_interval = QSpinBox()
            self.area_interval.setRange(1, 3600)
            self.area_interval.setSuffix(" сек")
            self.area_interval.setValue(int(fr24.get("livefeed_interval_seconds", 10)))
            self.area_priority = QSpinBox()
            self.area_priority.setRange(-100, 100)
            self.area_enabled = QCheckBox("Включена")
            self.area_enabled.setChecked(True)
            area_form.addRow("ID области", self.area_id)
            area_form.addRow("Название", self.area_name)
            area_form.addRow("Широта", self.area_latitude)
            area_form.addRow("Долгота", self.area_longitude)
            area_form.addRow("Радиус", self.area_radius)
            area_form.addRow("Интервал", self.area_interval)
            area_form.addRow("Приоритет", self.area_priority)
            area_form.addRow("", self.area_enabled)
            area_buttons = QHBoxLayout()
            add_area_button = QPushButton("Добавить / обновить область")
            add_area_button.clicked.connect(self._add_radar_area)
            remove_area_button = QPushButton("Удалить выбранную")
            remove_area_button.clicked.connect(self._remove_radar_area)
            area_buttons.addWidget(add_area_button)
            area_buttons.addWidget(remove_area_button)
            layout.addWidget(QLabel("Области радара"))
            layout.addLayout(area_form)
            layout.addLayout(area_buttons)
            self.area_table = QTableWidget(0, 7)
            self.area_table.setHorizontalHeaderLabels(
                ["ID", "Название", "Широта", "Долгота", "Радиус km", "Интервал", "Включена"]
            )
            self.area_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.area_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.area_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.area_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            layout.addWidget(self.area_table)
            self._refresh_radar_area_table()

            archive = self.settings.setdefault("archive", {})
            self.auto_cleanup_enabled = QCheckBox("Автоматически очищать архив раз в сутки")
            self.auto_cleanup_enabled.setChecked(bool(archive.get("auto_cleanup_enabled", False)))
            form.addRow("", self.auto_cleanup_enabled)
            self.retention_unlimited = QCheckBox("Хранить треки без ограничения по времени")
            self.retention_unlimited.setChecked(bool(archive.get("track_retention_unlimited", False)))
            self.retention_days = QSpinBox()
            self.retention_days.setRange(1, 36500)
            self.retention_days.setValue(int(archive.get("track_retention_days", 90)))
            self.retention_days.setEnabled(not self.retention_unlimited.isChecked())
            self.retention_unlimited.toggled.connect(
                lambda checked: self.retention_days.setEnabled(not checked)
            )
            self.raw_capture_unlimited = QCheckBox("Хранить raw BIN без ограничения по времени")
            self.raw_capture_unlimited.setChecked(bool(archive.get("raw_capture_retention_unlimited", False)))
            self.raw_capture_days = QSpinBox()
            self.raw_capture_days.setRange(1, 36500)
            self.raw_capture_days.setValue(int(archive.get("raw_capture_retention_days", 14)))
            self.raw_capture_days.setEnabled(not self.raw_capture_unlimited.isChecked())
            self.raw_capture_unlimited.toggled.connect(
                lambda checked: self.raw_capture_days.setEnabled(not checked)
            )
            self.raw_capture_max_size = QSpinBox()
            self.raw_capture_max_size.setRange(1, 1024)
            self.raw_capture_max_size.setValue(int(archive.get("raw_capture_max_size_gb", 5)))
            form.addRow("Глубина raw captures", self.raw_capture_days)
            form.addRow("", self.raw_capture_unlimited)
            form.addRow("Максимальный размер raw BIN, GB", self.raw_capture_max_size)
            self.max_archive_size = QSpinBox()
            self.max_archive_size.setRange(1, 100000)
            self.max_archive_size.setSuffix(" GB")
            self.max_archive_size.setValue(int(archive.get("max_size_gb", 20)))
            form.addRow("Срок хранения треков", self.retention_days)
            form.addRow("", self.retention_unlimited)
            form.addRow("Максимальный размер архива треков", self.max_archive_size)

            policy = QLabel(
                'OpenStreetMap Standard: только обычный интерактивный просмотр. '
                'Загрузка тайлов заранее и offline-карты для этого сервера запрещены. '
                '<a href="https://operations.osmfoundation.org/policies/tiles/">Правила использования тайлов</a>.'
            )
            policy.setOpenExternalLinks(True)
            policy.setWordWrap(True)
            layout.addWidget(policy)
            self.retention_preview_button = QPushButton("Предпросмотр очистки архива")
            self.retention_preview_button.setEnabled(self.runtime is not None)
            self.retention_preview_button.clicked.connect(self._preview_retention)
            self.retention_apply_button = QPushButton("Выполнить очистку сейчас")
            self.retention_apply_button.setEnabled(False)
            self.retention_apply_button.clicked.connect(self._apply_retention)
            layout.addWidget(self.retention_preview_button)
            layout.addWidget(self.retention_apply_button)
            self.backup_include_captures = QCheckBox("Включить raw captures")
            self.backup_include_logs = QCheckBox("Включить журналы")
            layout.addWidget(self.backup_include_captures)
            layout.addWidget(self.backup_include_logs)
            self.backup_create_button = QPushButton("Создать резервную копию")
            self.backup_verify_button = QPushButton("Проверить последнюю копию")
            self.backup_restore_button = QPushButton("Восстановить из копии…")
            for button in (
                self.backup_create_button,
                self.backup_verify_button,
                self.backup_restore_button,
            ):
                button.setEnabled(self.runtime is not None)
            self.backup_create_button.clicked.connect(self._create_backup)
            self.backup_verify_button.clicked.connect(self._verify_latest_backup)
            self.backup_restore_button.clicked.connect(self._restore_backup)
            layout.addWidget(self.backup_create_button)
            layout.addWidget(self.backup_verify_button)
            layout.addWidget(self.backup_restore_button)
            self.save_settings_button = QPushButton("Сохранить настройки")
            self.save_settings_button.clicked.connect(self._save_settings)
            layout.addWidget(self.save_settings_button)
            layout.addStretch(1)
            self.tabs.addTab(tab, "Настройки")

        def _center_map_from_inputs(self) -> None:
            latitude = self.radar_latitude.value()
            longitude = self.radar_longitude.value()
            zoom = self.radar_zoom.value()
            self.map_widget.center_on_coordinates(latitude, longitude, zoom)
            self._apply_radar_center(latitude, longitude, "Ручные координаты")
            self.statusBar().showMessage(
                "Карта и центр сбора установлены: {:.5f}, {:.5f}".format(latitude, longitude), 6000
            )

        def _apply_radar_center(self, latitude: float, longitude: float, name: str) -> None:
            """Persist selected radar center and update the active LiveFeed scheduler."""
            areas = list(self._radar_areas)
            if areas:
                primary = dict(areas[0])
                primary.update({"latitude": float(latitude), "longitude": float(longitude), "name": name})
                areas[0] = primary
            else:
                primary = {
                    "area_id": "radar-main", "name": name,
                    "latitude": float(latitude), "longitude": float(longitude),
                    "radius_km": 100.0,
                    "interval_seconds": int(self.settings.get("fr24", {}).get("livefeed_interval_seconds", 10)),
                    "priority": 100, "enabled": True,
                }
                areas.append(primary)
            self._radar_areas = areas
            self.settings.setdefault("radar", {})["areas"] = areas
            self.settings.setdefault("map", {})["center"] = [float(latitude), float(longitude)]
            self.settings["map"]["zoom"] = self.radar_zoom.value()
            if hasattr(self, "area_table"):
                self._refresh_radar_area_table()
            if hasattr(self, "area_latitude"):
                self.area_latitude.setValue(float(latitude))
                self.area_longitude.setValue(float(longitude))
                self.area_name.setText(name)
                self.area_id.setText(str(primary["area_id"]))
            try:
                save_settings(self.settings_path, self.settings)
            except Exception as exc:
                self.statusBar().showMessage("Центр выбран, но настройки не сохранены: {}".format(exc), 10000)
            if self.runtime is not None:
                try:
                    self.runtime.scheduler.add_or_update(RadarArea(
                        area_id=str(primary["area_id"]),
                        name=str(primary["name"]),
                        latitude=float(primary["latitude"]),
                        longitude=float(primary["longitude"]),
                        radius_km=float(primary["radius_km"]),
                        interval_seconds=float(primary.get("interval_seconds", 10)),
                        priority=int(primary.get("priority", 0)),
                        enabled=bool(primary.get("enabled", True)),
                    ))
                except Exception as exc:
                    self.statusBar().showMessage("Не удалось обновить область LiveFeed: {}".format(exc), 10000)
            elif self.runtime_factory is not None and self.settings.get("fr24", {}).get("har_path"):
                try:
                    runtime = self.runtime_factory(self.settings_path, event_bus=self.event_bus)
                    self._attach_runtime(runtime)
                except Exception as exc:
                    self._set_runtime_status("Центр сохранён; для запуска LiveFeed проверьте HAR: {}".format(exc))

        def _show_airports_on_map(self) -> None:
            airports = getattr(self, "_airport_catalog", [])
            if airports:
                map_items = [
                    {**airport, "_catalog_index": index}
                    for index, airport in enumerate(airports)
                ]
                self.map_widget.set_airports(map_items)

        def _populate_airport_combo(self) -> None:
            current = self.airport_combo.currentText() if hasattr(self, "airport_combo") else ""
            self.airport_combo.blockSignals(True)
            self.airport_combo.clear()
            self._airport_catalog = sorted(self._airport_catalog, key=lambda item: (
                str(item.get("municipality") or "").strip().casefold(),
                str(item.get("name") or "").strip().casefold(),
                str(item.get("country") or "").strip().casefold(),
            ))
            for airport in self._airport_catalog:
                codes = "/".join(dict.fromkeys(
                    str(airport.get(key) or "").strip()
                    for key in ("iata", "icao", "ident")
                    if str(airport.get(key) or "").strip()
                )) or "—"
                city = airport.get("municipality") or ""
                country = airport.get("country") or ""
                label = "{} — {} [{}] ({})".format(airport.get("name", "Airport"), city, codes, country)
                self.airport_combo.addItem(label, airport)
            self.airport_combo.setCurrentIndex(-1)
            self.airport_combo.setEditText(current)
            self.airport_combo.blockSignals(False)

        def _apply_selected_airport(self) -> None:
            airport = self.airport_combo.currentData()
            if not isinstance(airport, dict):
                text = self.airport_combo.currentText().strip().casefold()
                airport = next((
                    item for item in self._airport_catalog
                    if text and text in " ".join(str(item.get(key) or "") for key in (
                        "name", "municipality", "iata", "icao", "ident", "country"
                    )).casefold()
                ), None)
            if not isinstance(airport, dict):
                QMessageBox.information(self, "Аэропорт", "Выберите аэропорт или город из найденных результатов.")
                return
            index = next((i for i, item in enumerate(self._airport_catalog) if item is airport), -1)
            if index >= 0:
                self.airport_combo.setCurrentIndex(index)
                self.airport_combo.setEditText(self.airport_combo.itemText(index))
                self._select_radar_airport(index)

        def _select_airport_by_index(self, index: int) -> None:
            if isinstance(index, bool) or not 0 <= int(index) < len(self._airport_catalog):
                return
            index = int(index)
            label = self.airport_combo.itemText(index)
            self.airport_combo.blockSignals(True)
            self.airport_combo.setCurrentIndex(index)
            self.airport_combo.setEditText(label)
            if self.airport_combo.lineEdit() is not None:
                self.airport_combo.lineEdit().setText(label)
            self.airport_combo.blockSignals(False)
            self._select_radar_airport(index)
            self.statusBar().showMessage(f"Аэропорт выбран: {label}", 7000)

        def _select_airport_by_code(self, code: str) -> None:
            normalized = str(code).strip().casefold()
            if not normalized:
                return
            for index, airport in enumerate(self._airport_catalog):
                identifiers = {
                    str(airport.get(key) or "").strip().casefold()
                    for key in ("icao", "ident", "iata")
                    if str(airport.get(key) or "").strip()
                }
                names = {
                    str(airport.get(key) or "").strip().casefold()
                    for key in ("name", "municipality")
                    if str(airport.get(key) or "").strip()
                }
                if normalized in identifiers or normalized in names:
                    self._select_airport_by_index(index)
                    return
            self.statusBar().showMessage(f"Аэропорт «{code}» не найден в загруженном каталоге.", 7000)

        def _select_radar_airport(self, index: int) -> None:
            airport = self.airport_combo.itemData(index)
            if not isinstance(airport, dict) and 0 <= index < len(self._airport_catalog):
                airport = self._airport_catalog[index]
            if not isinstance(airport, dict):
                self.statusBar().showMessage("Не удалось получить данные выбранного аэропорта.", 7000)
                return
            latitude = float(airport["latitude"])
            longitude = float(airport["longitude"])
            name = str(airport.get("name") or airport.get("municipality") or "Аэропорт")
            code = airport.get("icao") or airport.get("ident") or airport.get("iata") or "airport"
            self.radar_latitude.setValue(latitude)
            self.radar_longitude.setValue(longitude)
            self.radar_zoom.setValue(max(8, self.radar_zoom.value()))
            label = self.airport_combo.itemText(index)
            self.airport_combo.setEditText(label)
            if self.airport_combo.lineEdit() is not None:
                self.airport_combo.lineEdit().setText(label)
            self.map_widget.center_on_coordinates(latitude, longitude, self.radar_zoom.value())
            self._apply_radar_center(latitude, longitude, name)
            message = "Радар: {} [{}] — {:.5f}, {:.5f}".format(name, code, latitude, longitude)
            if self.application_core is None:
                message += ". LiveFeed не подключён: укажите HAR в Настройки."
            self.statusBar().showMessage(message, 10000)

        def _refresh_airport_catalog(self) -> None:
            self.airport_refresh_button.setEnabled(False)
            self.airport_refresh_button.setText("Загрузка…")
            worker = _BackgroundTask(lambda: download_russian_airports(self.airport_catalog_path))
            worker.signals.completed.connect(self._airport_catalog_loaded)
            worker.signals.failed.connect(self._airport_catalog_failed)
            self._airport_catalog_worker = worker
            QThreadPool.globalInstance().start(worker)

        def _airport_catalog_loaded(self, airports) -> None:
            self._airport_catalog = airports
            self._populate_airport_combo()
            self._show_airports_on_map()
            self.airport_refresh_button.setEnabled(True)
            self.airport_refresh_button.setText("Обновить каталог")
            russian_count = sum(1 for item in airports if item.get("country") == "Russia")
            self.statusBar().showMessage(
                "Каталог обновлён: {} объектов России и {} крупных аэропортов мира; метки добавлены на карту".format(russian_count, len(airports) - russian_count),
                10000,
            )

        def _airport_catalog_failed(self, message: str) -> None:
            self.airport_refresh_button.setEnabled(True)
            self.airport_refresh_button.setText("Повторить обновление каталога")
            QMessageBox.warning(self, "Каталог аэропортов", "Не удалось загрузить каталог OurAirports. Доступны встроенные крупные аэропорты мира.\n" + message)

        def _browse_har(self) -> None:
            selected, _ = QFileDialog.getOpenFileName(
                self,
                "Выбрать HAR-захват FR24",
                self.har_path.text().strip(),
                "HAR files (*.har *.json);;All files (*.*)",
            )
            if selected:
                self.har_path.setText(selected)

        def _refresh_radar_area_table(self) -> None:
            self.area_table.setRowCount(len(self._radar_areas))
            for row, area in enumerate(self._radar_areas):
                values = (
                    area.get("area_id", ""),
                    area.get("name", ""),
                    area.get("latitude", ""),
                    area.get("longitude", ""),
                    area.get("radius_km", ""),
                    area.get("interval_seconds", ""),
                    "Да" if area.get("enabled", True) else "Нет",
                )
                for column, value in enumerate(values):
                    self.area_table.setItem(row, column, QTableWidgetItem(str(value)))

        def _add_radar_area(self) -> None:
            area = {
                "area_id": self.area_id.text().strip(),
                "name": self.area_name.text().strip(),
                "latitude": self.area_latitude.value(),
                "longitude": self.area_longitude.value(),
                "radius_km": self.area_radius.value(),
                "interval_seconds": self.area_interval.value(),
                "priority": self.area_priority.value(),
                "enabled": self.area_enabled.isChecked(),
            }
            if not area["area_id"] or not area["name"]:
                QMessageBox.warning(self, "Область радара", "Заполните ID и название области.")
                return
            existing = next(
                (index for index, item in enumerate(self._radar_areas)
                 if item.get("area_id") == area["area_id"]),
                None,
            )
            if existing is None:
                self._radar_areas.append(area)
            else:
                self._radar_areas[existing] = area
            self._refresh_radar_area_table()

        def _remove_radar_area(self) -> None:
            row = self.area_table.currentRow()
            if row < 0 or row >= len(self._radar_areas):
                return
            self._radar_areas.pop(row)
            self._refresh_radar_area_table()

        def _backup_manager_without_writer(self):
            from ..archive.backup import BackupManager
            return BackupManager(
                root=self.runtime.root,
                settings_path=self.settings_path,
                archive_writer=None,
                track_repository=self.runtime.track_repository,
                har_path=self.settings.get("fr24", {}).get("har_path") or None,
            )

        def _start_backup_task(self, mode: str, callback) -> None:
            if self.runtime is None or self._backup_busy:
                return
            self._backup_busy = True
            for button in (
                self.backup_create_button,
                self.backup_verify_button,
                self.backup_restore_button,
            ):
                button.setEnabled(False)
            self.statusBar().showMessage("Выполняется операция резервного копирования…")
            worker = _BackgroundTask(callback)
            worker.signals.completed.connect(
                lambda result, task_mode=mode: self._backup_completed(task_mode, result)
            )
            worker.signals.failed.connect(self._backup_failed)
            self._backup_worker = worker
            QThreadPool.globalInstance().start(worker)

        def _create_backup(self) -> None:
            if self.runtime is None:
                return
            state = getattr(self.application_core.state, "value", self.application_core.state)
            if state == "stopping":
                QMessageBox.warning(self, "Резервная копия", "Дождитесь завершения остановки сборщика.")
                return
            if state == "stopped" and not getattr(self.application_core, "can_start", False):
                manager = self._backup_manager_without_writer()
            else:
                manager = self.runtime.backup_manager
            categories = ["settings", "archive"]
            if self.backup_include_captures.isChecked():
                categories.append("captures")
            if self.backup_include_logs.isChecked():
                categories.append("logs")
            self._start_backup_task(
                "create",
                lambda: manager.create_backup(categories=categories),
            )

        def _verify_latest_backup(self) -> None:
            if self.runtime is None:
                return
            manager = self.runtime.backup_manager
            candidates = sorted(
                manager.backup_root.glob("backup_*"),
                reverse=True,
            ) if manager.backup_root.exists() else []
            if not candidates:
                QMessageBox.information(self, "Резервные копии", "Резервных копий пока нет.")
                return
            latest = candidates[0]
            self._start_backup_task("verify", lambda: manager.verify_backup(latest))

        def _restore_backup(self) -> None:
            if self.runtime is None:
                return
            state = getattr(self.application_core.state, "value", self.application_core.state)
            if state != "stopped":
                QMessageBox.warning(
                    self, "Восстановление",
                    "Перед восстановлением остановите сборщик.",
                )
                return
            if getattr(self.application_core, "can_start", False):
                if not self.application_core.stop(timeout=10):
                    QMessageBox.warning(self, "Восстановление", "Не удалось завершить работу сборщика.")
                    return
            selected = QFileDialog.getExistingDirectory(
                self,
                "Выбрать резервную копию",
                str(self.runtime.backup_manager.backup_root),
            )
            if not selected:
                return
            answer = QMessageBox.question(
                self,
                "Восстановление архива",
                "Текущие настройки и файлы будут сохранены в отдельную safety-копию. "
                "Файлы из выбранной копии будут восстановлены; дополнительные текущие файлы не удаляются. "
                "После восстановления приложение закроется для перезагрузки данных. Продолжить?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            manager = self._backup_manager_without_writer()
            self._start_backup_task(
                "restore",
                lambda: manager.restore_backup(selected),
            )

        def _backup_completed(self, mode: str, result) -> None:
            self._backup_busy = False
            enabled = self.runtime is not None
            for button in (
                self.backup_create_button,
                self.backup_verify_button,
                self.backup_restore_button,
            ):
                button.setEnabled(enabled)
            if mode == "create":
                message = (
                    f"Создана копия: {result.path}\n"
                    f"Файлов: {result.file_count}\n"
                    f"Размер: {self._format_bytes(result.total_bytes)}"
                )
                QMessageBox.information(self, "Резервная копия", message)
            elif mode == "verify":
                message = (
                    f"Проверка: {'успешно' if result.valid else 'ошибка'}\n"
                    f"Файлов: {result.file_count}\n"
                    f"Размер: {self._format_bytes(result.total_bytes)}"
                )
                if result.errors:
                    message += "\n" + "\n".join(result.errors)
                box = QMessageBox.information if result.valid else QMessageBox.warning
                box(self, "Проверка резервной копии", message)
            elif mode == "restore":
                message = (
                    f"Восстановлено файлов: {result.restored_files}\n"
                    f"Safety-копия текущего состояния: {result.safety_backup}"
                )
                if result.errors:
                    message += "\nОшибки:\n" + "\n".join(result.errors)
                    QMessageBox.warning(self, "Восстановление завершено с ошибками", message)
                else:
                    QMessageBox.information(self, "Восстановление завершено", message)
                self.close()
            self.statusBar().showMessage("Операция резервного копирования завершена", 7000)

        def _backup_failed(self, message: str) -> None:
            self._backup_busy = False
            enabled = self.runtime is not None
            for button in (
                self.backup_create_button,
                self.backup_verify_button,
                self.backup_restore_button,
            ):
                button.setEnabled(enabled)
            QMessageBox.warning(self, "Ошибка резервного копирования", message)
            self.statusBar().showMessage("Ошибка резервного копирования", 7000)

        @staticmethod
        def _format_bytes(value: int) -> str:
            amount = float(value)
            for unit in ("B", "KB", "MB", "GB", "TB"):
                if amount < 1024 or unit == "TB":
                    return f"{amount:.1f} {unit}"
                amount /= 1024
            return f"{amount:.1f} TB"

        def _preview_retention(self) -> None:
            self._start_retention_task("preview")

        def _apply_retention(self) -> None:
            preview = self._last_retention_preview
            if self.runtime is None or self._retention_busy or preview is None:
                return
            if preview.files_to_rewrite <= 0:
                return
            answer = QMessageBox.question(
                self,
                "Очистка архива треков",
                f"По предварительному расчёту будет удалено точек: {preview.records_removed}. "
                f"Освободится: {self._format_bytes(preview.bytes_reclaimable)}. "
                "Исходные JSONL-файлы будут сохранены в backups/retention. Продолжить?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._start_retention_task("apply")

        def _start_retention_task(self, mode: str) -> None:
            if self.runtime is None or self._retention_busy:
                return
            self._retention_busy = True
            self.retention_preview_button.setEnabled(False)
            self.retention_apply_button.setEnabled(False)
            self.statusBar().showMessage("Выполняется анализ/очистка архива…")
            callback = (
                self.runtime.maintenance_service.preview
                if mode == "preview"
                else self.runtime.maintenance_service.run_now
            )
            worker = _BackgroundTask(callback)
            worker.signals.completed.connect(
                lambda result, task_mode=mode: self._retention_completed(task_mode, result)
            )
            worker.signals.failed.connect(self._retention_failed)
            self._retention_worker = worker
            QThreadPool.globalInstance().start(worker)

        def _retention_completed(self, mode: str, result) -> None:
            self._retention_busy = False
            enabled = self.runtime is not None
            self.retention_preview_button.setEnabled(enabled)
            preview = result if mode == "preview" else result.preview
            self._last_retention_preview = preview if mode == "preview" else None
            has_changes = (
                preview.files_to_rewrite > 0
                or getattr(preview, "files_to_delete", 0) > 0
            )
            self.retention_apply_button.setEnabled(mode == "preview" and has_changes)
            message = (
                f"Размер до: {self._format_bytes(preview.total_before_bytes)}\n"
                f"Размер после: {self._format_bytes(preview.total_after_bytes)}\n"
                f"Освободится: {self._format_bytes(preview.bytes_reclaimable)}\n"
                f"Объектов к удалению: {preview.records_removed}\n"
                f"Файлов треков к переписыванию: {preview.files_to_rewrite}\n"
                f"Защищённых самолётов: {preview.protected_flights}"
            )
            if hasattr(preview, "raw_captures"):
                message += f"\nRaw BIN к удалению: {preview.raw_captures.files_to_delete}"
            if mode == "apply":
                message += f"\nРезервных копий треков: {len(result.backup_paths)}"
                if result.errors:
                    message += "\nОшибки:\n" + "\n".join(result.errors)
            if preview.warnings:
                message += "\nПредупреждения:\n" + "\n".join(preview.warnings)
            QMessageBox.information(
                self,
                "Предпросмотр очистки" if mode == "preview" else "Очистка архива завершена",
                message,
            )
            self.statusBar().showMessage(
                "Очистка архива завершена" if mode == "apply" else "Предпросмотр готов",
                7000,
            )

        def _retention_failed(self, message: str) -> None:
            self._retention_busy = False
            self._last_retention_preview = None
            enabled = self.runtime is not None
            self.retention_preview_button.setEnabled(enabled)
            self.retention_apply_button.setEnabled(False)
            QMessageBox.warning(self, "Ошибка обслуживания архива", message)
            self.statusBar().showMessage("Ошибка обслуживания архива", 7000)

        def _update_api_status(self) -> None:
            server = getattr(self.runtime, "api_server", None) if self.runtime is not None else None
            if server is None or not server.running:
                self.api_status_label.setText("API Collector: выключен")
                self.api_status_label.setToolTip("Включите API в настройках и пересоздайте runtime.")
                return
            urls = server.urls()
            self.api_status_label.setText("API: " + "  |  ".join(urls))
            self.api_status_label.setToolTip(
                "GET /health\nGET /api/v1/status\nGET /api/v1/flights\n"
                "GET /api/v1/flights/{fr24_id}\nGET /api/v1/aircraft\n"
                "GET /api/v1/aircraft/{icao24}"
            )

        def _attach_runtime(self, runtime) -> None:
            self.runtime = runtime
            self._update_api_status()
            self.application_core = runtime.application_core
            self.flight_repository = runtime.flight_repository
            self.aircraft_repository = runtime.aircraft_repository
            self.track_repository = runtime.track_repository
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(False)
            self.retention_preview_button.setEnabled(True)
            self.retention_apply_button.setEnabled(False)
            self.backup_create_button.setEnabled(True)
            self.backup_verify_button.setEnabled(True)
            self.backup_restore_button.setEnabled(True)
            self.analysis_refresh_button.setEnabled(True)
            self._last_retention_preview = None
            self._load_initial_archive()
            self._set_runtime_status("Runtime сконфигурирован; сбор остановлен")

        def _save_settings(self) -> None:
            previous_fr24 = self.settings.get("fr24", {})
            previous_radar = self.settings.get("radar", {})
            previous_api = self.settings.get("api", {})
            updated = json.loads(json.dumps(self.settings))
            map_settings = updated.setdefault("map", {})
            map_settings.update({
                "provider": self.map_provider.currentData(),
                "tile_url": self.tile_url.text().strip(),
                "attribution": self.map_attribution.text().strip(),
                "tile_cache_limit_mb": self.tile_cache.value(),
                "max_zoom": self.max_zoom.value(),
                "flight_card_fields": {key: checkbox.isChecked() for key, checkbox in self.flight_card_checks.items()},
            })
            fr24 = updated.setdefault("fr24", {})
            fr24.update({
                "har_path": self.har_path.text().strip(),
                "livefeed_interval_seconds": self.request_interval.value(),
                "min_request_interval_seconds": self.min_request_interval.value(),
                "timeout_seconds": self.request_timeout.value(),
            })
            updated.setdefault("radar", {})["areas"] = list(self._radar_areas)
            updated.setdefault("api", {}).update({
                "enabled": self.api_enabled.isChecked(),
                "host": self.api_host.text().strip(),
                "port": self.api_port.value(),
            })
            archive = updated.setdefault("archive", {})
            archive.update({
                "track_retention_days": self.retention_days.value(),
                "track_retention_unlimited": self.retention_unlimited.isChecked(),
                "max_size_gb": self.max_archive_size.value(),
                "raw_capture_retention_days": self.raw_capture_days.value(),
                "raw_capture_retention_unlimited": self.raw_capture_unlimited.isChecked(),
                "raw_capture_max_size_gb": self.raw_capture_max_size.value(),
                "auto_cleanup_enabled": self.auto_cleanup_enabled.isChecked(),
            })
            try:
                save_settings(self.settings_path, updated)
                self.settings = updated
                self.map_widget.set_cache_limit(map_settings["tile_cache_limit_mb"])
                self.map_widget.set_provider(
                    tile_url=map_settings["tile_url"],
                    attribution=map_settings["attribution"],
                    max_zoom=map_settings["max_zoom"],
                )
                if self.runtime is not None:
                    retention_days = (
                        None if archive["track_retention_unlimited"]
                        else archive["track_retention_days"]
                    )
                    self.runtime.retention_manager.update_policy(TrackRetentionPolicy(
                        max_age_days=retention_days,
                        max_size_bytes=(
                            archive["max_size_gb"] * 1024**3
                            if archive["max_size_gb"] is not None else None
                        ),
                        protected_flight_ids=frozenset(archive.get("protected_flight_ids", [])),
                        protect_active_flights=True,
                    ))
                    self.runtime.maintenance_service.auto_cleanup_enabled = archive["auto_cleanup_enabled"]
                    raw_capture_days = (
                        None if archive["raw_capture_retention_unlimited"]
                        else archive["raw_capture_retention_days"]
                    )
                    self.runtime.raw_capture_retention_manager.update_policy(
                        RawCaptureRetentionPolicy(
                            max_age_days=raw_capture_days,
                            max_size_bytes=archive["raw_capture_max_size_gb"] * 1024**3,
                        )
                    )

                    self._last_retention_preview = None
                    self.retention_apply_button.setEnabled(False)
            except Exception as exc:
                QMessageBox.warning(self, "Ошибка настроек", str(exc))
                return

            runtime_changed = (
                previous_fr24 != fr24
                or previous_radar != updated.get("radar", {})
                or previous_api != updated.get("api", {})
                or self.settings.get("enrichment", {}) != updated.get("enrichment", {})
            )
            if self.application_core is None and self.runtime_factory is not None:
                if fr24.get("har_path") and updated["radar"]["areas"]:
                    try:
                        runtime = self.runtime_factory(
                            self.settings_path,
                            event_bus=self.event_bus,
                        )
                        self._attach_runtime(runtime)
                    except Exception as exc:
                        self._set_runtime_status(f"Настройки сохранены; runtime не запущен: {exc}")
            elif self.application_core is not None and runtime_changed:
                if self.runtime_factory is not None and getattr(self.application_core, "can_start", False):
                    self._stop_collection()
                    self.statusBar().showMessage(
                        "Настройки сохранены; runtime пересоздан с новыми параметрами.",
                        7000,
                    )
                else:
                    self.statusBar().showMessage(
                        "Настройки сохранены. Остановите сборщик, чтобы пересоздать runtime с новыми параметрами.",
                        10000,
                    )
            else:
                self.statusBar().showMessage("Настройки сохранены", 5000)

        def _start_collection(self) -> None:
            if self.application_core is None:
                return
            try:
                self.application_core.start()
            except Exception as exc:
                QMessageBox.warning(self, "Ошибка запуска", str(exc))
                return
            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            self._set_runtime_status("Сбор запущен")

        def _stop_collection(self) -> None:
            if self.application_core is None:
                return
            if not self.application_core.stop(timeout=10):
                QMessageBox.warning(
                    self, "Остановка",
                    "Активный запрос ещё выполняется. Повторите остановку после его завершения.",
                )
                return
            self.stop_button.setEnabled(False)
            if self.runtime_factory is not None and self.runtime is not None:
                try:
                    replacement = self.runtime_factory(
                        self.settings_path,
                        event_bus=self.event_bus,
                    )
                    self._attach_runtime(replacement)
                    self._set_runtime_status("Сбор остановлен; runtime пересоздан и готов к запуску")
                except Exception as exc:
                    self.start_button.setEnabled(False)
                    self._set_runtime_status(f"Сбор остановлен; не удалось пересоздать runtime: {exc}")
            else:
                self.start_button.setEnabled(bool(getattr(self.application_core, "can_start", True)))
                self._set_runtime_status("Сбор остановлен")

        def _field_value(self, flight, name: str):
            value = getattr(flight, name, None)
            return value.value if value is not None else None

        def _flight_payload(self, flight) -> dict[str, Any]:
            icao24 = flight.aircraft_icao24
            aircraft = None
            if icao24 and self.aircraft_repository is not None:
                try:
                    aircraft = self.aircraft_repository.get_optional(icao24)
                except Exception:
                    aircraft = None
            registration = self._field_value(flight, "registration")
            aircraft_type = self._field_value(flight, "aircraft_type")
            if aircraft is not None:
                registration = registration or (
                    aircraft.registration.value if aircraft.registration else None
                )
                aircraft_type = aircraft_type or (
                    aircraft.aircraft_type.value if aircraft.aircraft_type else None
                )
            return {
                "fr24_id": str(flight.fr24_id),
                "icao24": icao24,
                "aircraft_description": (
                    aircraft.description.value if aircraft is not None and aircraft.description else None
                ),
                "country_of_reg": (
                    aircraft.country_of_reg.value if aircraft is not None and aircraft.country_of_reg else None
                ),
                "callsign": self._field_value(flight, "callsign"),
                "flight_number": self._field_value(flight, "flight_number"),
                "registration": registration,
                "aircraft_type": aircraft_type,
                "origin": self._field_value(flight, "origin"),
                "destination": self._field_value(flight, "destination"),
                "latitude": self._field_value(flight, "latitude"),
                "longitude": self._field_value(flight, "longitude"),
                "altitude": self._field_value(flight, "altitude_ft"),
                "speed": self._field_value(flight, "ground_speed_kt"),
                "track": self._field_value(flight, "track_deg"),
                "vertical_speed": self._field_value(flight, "vertical_speed_fpm"),
                "squawk": self._field_value(flight, "squawk"),
                "on_ground": self._field_value(flight, "on_ground"),
                "first_seen": flight.first_seen.isoformat() if flight.first_seen else None,
                "last_seen": flight.last_seen.isoformat() if flight.last_seen else None,
                "last_position_time": (
                    flight.last_position_time.isoformat() if flight.last_position_time else None
                ),
                "status": flight.status.value,
            }

        @Slot(object)
        def _on_event(self, event) -> None:
            if event.event_type == "FlightUpdated":
                flight = None
                if self.flight_repository is not None and event.entity_id:
                    try:
                        flight = self.flight_repository.get_optional(event.entity_id)
                    except Exception:
                        flight = None
                if flight is not None:
                    payload = self._flight_payload(flight)
                else:
                    payload = dict(event.payload)
                identifier = str(event.entity_id or payload.get("fr24_id", ""))
                if identifier:
                    self._flights[identifier] = payload
                    self._refresh_flight_views()
                    self._refresh_history_flights()
            elif event.event_type == "AircraftUpdated":
                identifier = str(event.payload.get("icao24", event.entity_id or ""))
                if identifier:
                    payload = dict(event.payload)
                    if self.aircraft_repository is not None:
                        try:
                            aircraft = self.aircraft_repository.get_optional(identifier)
                            if aircraft is not None:
                                payload.update({
                                    "registration": aircraft.registration.value if aircraft.registration else None,
                                    "aircraft_type": aircraft.aircraft_type.value if aircraft.aircraft_type else None,
                                    "aircraft_description": aircraft.description.value if aircraft.description else None,
                                    "country_of_reg": aircraft.country_of_reg.value if aircraft.country_of_reg else None,
                                    "last_seen": aircraft.last_seen.isoformat() if aircraft.last_seen else None,
                                    "flight_ids": sorted(aircraft.flight_ids),
                                })
                        except Exception:
                            pass
                    self._aircrafts[identifier] = payload
                    self._refresh_aircraft_view()
            elif event.event_type == "ApplicationStateChanged":
                self._set_runtime_status(str(event.payload.get("state", "")))
                state = event.payload.get("state")
                active = state in {"starting", "running", "stopping"}
                can_start = bool(
                    self.application_core is not None
                    and getattr(self.application_core, "can_start", True)
                )
                self.start_button.setEnabled(not active and can_start)
                self.stop_button.setEnabled(state in {"running", "stopping"})
            elif event.event_type == "LiveFeedCycleCompleted":
                self.statusBar().showMessage(
                    "LiveFeed {}: самолётов {}, выбранных {}, точек трека {}".format(
                        event.entity_id or "", event.payload.get("flight_count", 0),
                        event.payload.get("selected_count", 0),
                        event.payload.get("track_points_written", 0),
                    ), 5000
                )
            elif event.event_type == "RawCaptureStored":
                self.statusBar().showMessage(
                    f"Raw capture сохранён: {event.payload.get('capture_path', '')}",
                    5000,
                )
            elif event.event_type == "RawCaptureFailed":
                self.statusBar().showMessage(
                    f"Ошибка raw capture: {event.payload.get('error', '')}",
                    10000,
                )
            elif event.event_type == "WorkerError":
                self.statusBar().showMessage(
                    f"Ошибка {event.entity_id}: {event.payload.get('error', '')}"
                )
            elif event.event_type == "FlightDetailsEnriched":
                self.statusBar().showMessage(f"FlightDetails обновлён: {event.entity_id}", 5000)
                if event.entity_id and self.flight_repository is not None:
                    try:
                        flight = self.flight_repository.get_optional(event.entity_id)
                        if flight:
                            self._flights[str(event.entity_id)] = self._flight_payload(flight)
                            self._refresh_flight_views()
                    except Exception:
                        pass

        def _refresh_flight_views(self) -> None:
            rows = list(self._flights.values())
            rows.sort(key=lambda item: item.get("fr24_id", ""))
            needle = self.flights_search.text().strip().casefold() if hasattr(self, "flights_search") else ""
            radar_needle = self.radar_search.text().strip().casefold() if hasattr(self, "radar_search") else ""
            search_fields = (
                "fr24_id", "callsign", "flight_number", "icao24", "registration",
                "aircraft_type", "origin", "destination", "airline",
            )
            filtered = [
                item for item in rows
                if not needle or needle in " ".join(str(item.get(key) or "") for key in search_fields).casefold()
            ]
            radar_filtered = [
                item for item in rows
                if not radar_needle or radar_needle in " ".join(
                    str(item.get(key) or "") for key in search_fields
                ).casefold()
            ]
            self._fill_flight_table(self.radar_table, radar_filtered)
            self._fill_flight_table(self.flights_table, filtered)
            self._refresh_live_map()
            if self._selected_flight_id:
                self._show_flight_details(self._selected_flight_id)

        def _refresh_live_map(self) -> None:
            now = datetime.now(timezone.utc)
            live_flights = []
            for item in self._flights.values():
                if item.get("status") not in {"new", "active", "stale"}:
                    continue
                if item.get("latitude") is None or item.get("longitude") is None:
                    continue
                raw_seen = item.get("last_position_time") or item.get("last_seen")
                if not raw_seen:
                    continue
                try:
                    last_seen = datetime.fromisoformat(str(raw_seen).replace("Z", "+00:00"))
                    if last_seen.tzinfo is None:
                        last_seen = last_seen.replace(tzinfo=timezone.utc)
                    age_seconds = (now - last_seen.astimezone(timezone.utc)).total_seconds()
                except (TypeError, ValueError):
                    continue
                max_age = int(self.settings.get("map", {}).get("flight_marker_max_age_seconds", 300))
                if 0 <= age_seconds <= max_age:
                    live_flights.append({
                        "fr24_id": item.get("fr24_id"),
                        "callsign": item.get("callsign"),
                        "flight_number": item.get("flight_number"),
                        "latitude": item.get("latitude"),
                        "longitude": item.get("longitude"),
                        "altitude": item.get("altitude"),
                        "speed": item.get("speed"),
                        "vertical_speed": item.get("vertical_speed"),
                        "squawk": item.get("squawk"),
                        "on_ground": item.get("on_ground"),
                        "last_seen": raw_seen,
                        "track": item.get("track"),
                        "origin": item.get("origin"),
                        "destination": item.get("destination"),
                        "aircraft_type": item.get("aircraft_type"),
                        "registration": item.get("registration"),
                        "icao24": item.get("icao24"),
                        "aircraft_description": item.get("aircraft_description"),
                        "country_of_reg": item.get("country_of_reg"),
                        "card_fields": self.settings.get("map", {}).get("flight_card_fields", {}),
                    })
            self.map_widget.update_flights(live_flights)

        def _fill_flight_table(self, table: QTableWidget, rows: list[dict[str, Any]]) -> None:
            selected = self._selected_flight_id
            sorting = table.isSortingEnabled()
            table.setSortingEnabled(False)
            table.blockSignals(True)
            table.setRowCount(len(rows))
            selected_row = -1
            for row_index, item in enumerate(rows):
                values = (
                    item.get("callsign") or "—",
                    item.get("flight_number") or "—",
                    item.get("altitude") if item.get("altitude") is not None else "—",
                    item.get("speed") if item.get("speed") is not None else "—",
                    item.get("icao24") or "—",
                )
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(str(value))
                    cell.setData(Qt.ItemDataRole.UserRole, str(item.get("fr24_id", "")))
                    table.setItem(row_index, column, cell)
                if str(item.get("fr24_id")) == selected:
                    selected_row = row_index
            table.blockSignals(False)
            table.setSortingEnabled(sorting)
            if selected:
                for row_index in range(table.rowCount()):
                    cell = table.item(row_index, 0)
                    if cell is not None and str(cell.data(Qt.ItemDataRole.UserRole)) == selected:
                        table.selectRow(row_index)
                        break

        def _on_table_selection(self) -> None:
            items = self.radar_table.selectedItems()
            if items:
                self._select_flight(str(items[0].data(Qt.ItemDataRole.UserRole)))

        def _on_flights_tab_selection(self) -> None:
            items = self.flights_table.selectedItems()
            if items:
                self._select_flight(str(items[0].data(Qt.ItemDataRole.UserRole)))

        def _select_flight(self, fr24_id: str, payload_json: str = "") -> None:
            identifier = str(fr24_id).strip()
            if not identifier:
                return
            self._selected_flight_id = identifier

            try:
                marker_payload = json.loads(payload_json) if payload_json else {}
            except (TypeError, ValueError):
                marker_payload = {}
            if not isinstance(marker_payload, dict):
                marker_payload = {}

            # Always re-read the archive. FlightUpdated can arrive before the
            # asynchronous ArchiveWriter has persisted the complete Flight;
            # in that case the event cache contains only a partial payload.
            stored_payload = None
            if self.flight_repository is not None:
                try:
                    flight = self.flight_repository.get_optional(identifier)
                    if flight is not None:
                        stored_payload = self._flight_payload(flight)
                except Exception as exc:
                    self.statusBar().showMessage(
                        f"Не удалось обновить данные рейса из архива: {exc}", 8000
                    )

            allowed = {
                "fr24_id", "icao24", "callsign", "flight_number", "registration",
                "aircraft_type", "aircraft_description", "country_of_reg",
                "origin", "destination", "latitude", "longitude",
                "altitude", "speed", "track", "vertical_speed", "squawk",
                "on_ground", "first_seen", "last_seen", "last_position_time", "status",
            }
            marker_payload = {
                key: value for key, value in marker_payload.items()
                if key in allowed and value is not None
                and not (isinstance(value, str) and not value.strip())
            }
            item = merge_flight_selection_payload(
                self._flights.get(identifier),
                stored_payload,
                marker_payload,
            )
            # Older event payloads and alternate decoders may use domain names.
            aliases = {
                "aircraft_icao24": "icao24", "altitude_ft": "altitude",
                "ground_speed_kt": "speed", "track_deg": "track",
                "vertical_speed_fpm": "vertical_speed",
            }
            for source, target in aliases.items():
                if item.get(target) is None and item.get(source) is not None:
                    item[target] = item[source]
            # Resolve the physical aircraft independently from the flight row.
            icao24 = str(item.get("icao24") or "").strip().upper()
            if icao24 and self.aircraft_repository is not None:
                try:
                    aircraft = self.aircraft_repository.get_optional(icao24)
                    if aircraft is not None:
                        aircraft_payload = {
                            "registration": aircraft.registration.value if aircraft.registration else None,
                            "aircraft_type": aircraft.aircraft_type.value if aircraft.aircraft_type else None,
                            "aircraft_description": aircraft.description.value if aircraft.description else None,
                            "country_of_reg": aircraft.country_of_reg.value if aircraft.country_of_reg else None,
                        }
                        item = merge_flight_selection_payload(item, aircraft_payload, None)
                        self._aircrafts[icao24] = {
                            **self._aircrafts.get(icao24, {}), **aircraft_payload,
                            "flight_ids": sorted(aircraft.flight_ids),
                            "last_seen": aircraft.last_seen.isoformat() if aircraft.last_seen else None,
                        }
                except Exception as exc:
                    self.statusBar().showMessage(f"Не удалось загрузить карточку самолёта {icao24}: {exc}", 8000)
            item["fr24_id"] = identifier
            self._flights[identifier] = item
            self._show_flight_details(identifier)
            populated = sum(
                item.get(key) is not None
                for key in (
                    "icao24", "callsign", "flight_number", "registration",
                    "aircraft_type", "origin", "destination", "altitude",
                    "speed", "track", "vertical_speed", "squawk", "on_ground",
                )
            )
            if populated:
                self.statusBar().showMessage(
                    f"Выбран рейс {identifier}: загружены данные ({populated} полей).", 5000
                )
            else:
                self.statusBar().showMessage(
                    f"Рейс {identifier} выбран, но данных пока нет ни в LiveFeed, ни в архиве.", 8000
                )
            for table in (self.radar_table, self.flights_table):
                table.blockSignals(True)
                for row in range(table.rowCount()):
                    cell = table.item(row, 0)
                    if cell is not None and str(cell.data(Qt.ItemDataRole.UserRole)) == self._selected_flight_id:
                        table.selectRow(row)
                        break
                table.blockSignals(False)
            self.map_widget.center_on_flight(self._selected_flight_id)
            if self.track_repository is not None:
                try:
                    points = self.track_repository.list(self._selected_flight_id)
                    self.map_widget.set_track([
                        {"latitude": point.latitude, "longitude": point.longitude}
                        for point in points
                    ])
                except Exception:
                    self.map_widget.clear_track()

        def _airport_city_for_code(self, code: Any) -> str | None:
            normalized = str(code or "").strip().upper()
            if not normalized:
                return None
            for airport in self._airport_catalog:
                codes = {
                    str(airport.get("iata") or "").strip().upper(),
                    str(airport.get("icao") or "").strip().upper(),
                    str(airport.get("ident") or "").strip().upper(),
                }
                if normalized in codes:
                    city = str(airport.get("municipality") or "").strip()
                    country = str(airport.get("country") or "").strip()
                    if city and country:
                        return f"{city}, {country}"
                    return city or country or None
            return None

        def _airline_name_for_flight(self, item: dict[str, Any]) -> str | None:
            iata_names = {
                "SU": "Аэрофлот", "S7": "S7 Airlines", "DP": "Победа", "UT": "ЮТэйр",
                "FV": "Россия", "U6": "Уральские авиалинии", "WZ": "Red Wings",
                "J2": "Азербайджанские авиалинии", "TK": "Turkish Airlines",
                "EK": "Emirates", "QR": "Qatar Airways", "FZ": "flydubai", "G9": "Air Arabia",
                "LH": "Lufthansa", "BA": "British Airways", "AF": "Air France", "KL": "KLM",
                "LX": "SWISS", "OS": "Austrian Airlines", "LO": "LOT Polish Airlines",
                "IB": "Iberia", "TP": "TAP Air Portugal", "FR": "Ryanair", "W6": "Wizz Air",
                "PC": "Pegasus Airlines", "A3": "Aegean Airlines", "AA": "American Airlines",
                "DL": "Delta Air Lines", "UA": "United Airlines", "AC": "Air Canada",
                "QF": "Qantas", "SQ": "Singapore Airlines", "CX": "Cathay Pacific",
                "NH": "All Nippon Airways", "JL": "Japan Airlines", "KE": "Korean Air",
                "OZ": "Asiana Airlines", "AI": "Air India", "ET": "Ethiopian Airlines",
                "MS": "EgyptAir", "RJ": "Royal Jordanian", "LY": "EL AL",
            }
            flight_number = str(item.get("flight_number") or "").strip().upper()
            iata_code = "".join(ch for ch in flight_number if ch.isalpha())[:2]
            if iata_code in iata_names:
                return iata_names[iata_code]
            icao_names = {
                "AFL": "Аэрофлот", "SBI": "S7 Airlines", "PBD": "Победа",
                "UTA": "ЮТэйр", "SDM": "Россия", "SVR": "Уральские авиалинии",
                "AZE": "Азербайджанские авиалинии", "THY": "Turkish Airlines",
                "UAE": "Emirates", "QTR": "Qatar Airways", "FDB": "flydubai",
                "ABY": "Air Arabia", "DLH": "Lufthansa", "BAW": "British Airways",
                "AFR": "Air France", "KLM": "KLM", "SWR": "SWISS", "AUA": "Austrian Airlines",
                "LOT": "LOT Polish Airlines", "IBE": "Iberia", "TAP": "TAP Air Portugal",
                "RYR": "Ryanair", "WZZ": "Wizz Air", "PGT": "Pegasus Airlines",
                "AEE": "Aegean Airlines", "AAL": "American Airlines", "DAL": "Delta Air Lines",
                "UAL": "United Airlines", "ACA": "Air Canada", "QFA": "Qantas",
                "SIA": "Singapore Airlines", "CPA": "Cathay Pacific", "ANA": "All Nippon Airways",
                "JAL": "Japan Airlines", "KAL": "Korean Air", "AAR": "Asiana Airlines",
                "AIC": "Air India", "ETH": "Ethiopian Airlines", "MSR": "EgyptAir",
                "RJA": "Royal Jordanian", "ELY": "EL AL",
            }
            callsign = str(item.get("callsign") or "").strip().upper()
            icao_code = "".join(ch for ch in callsign if ch.isalpha())[:3]
            return icao_names.get(icao_code)

        def _show_flight_details(self, fr24_id: str) -> None:
            item = self._flights.get(str(fr24_id))
            if not item:
                for key in self.detail_labels:
                    self.detail_labels[key].setText("—")
                self.detail_labels["fr24_id"].setText(str(fr24_id))
                return
            values = {
                "fr24_id": item.get("fr24_id"),
                "icao24": item.get("icao24"),
                "callsign": item.get("callsign"),
                "flight_number": item.get("flight_number"),
                "registration": item.get("registration"),
                "aircraft_type": item.get("aircraft_type"),
                "route": " → ".join(str(item.get(key)) for key in ("origin", "destination") if item.get(key)) or None,
                "altitude": item.get("altitude"),
                "speed": item.get("speed"),
                "track": item.get("track"),
                "vertical_speed": item.get("vertical_speed"),
                "squawk": item.get("squawk"),
                "on_ground": item.get("on_ground"),
                "country_of_reg": item.get("country_of_reg"),
                "airline": item.get("airline") or self._airline_name_for_flight(item),
                "origin_city": self._airport_city_for_code(item.get("origin")),
                "destination_city": self._airport_city_for_code(item.get("destination")),
                "aircraft_description": item.get("aircraft_description"),
                "flight_count": len(self._aircrafts.get(str(item.get("icao24") or "").upper(), {}).get("flight_ids", [])),
                "last_seen": item.get("last_seen"),
            }
            for key, value in values.items():
                self.detail_labels[key].setText("—" if value is None else str(value))

        def _refresh_aircraft_view(self) -> None:
            rows = sorted(self._aircrafts.items())
            needle = self.aircraft_search.text().strip().casefold() if hasattr(self, "aircraft_search") else ""
            filtered = []
            for icao24, item in rows:
                values = (
                    icao24,
                    item.get("registration") or "—",
                    item.get("aircraft_type") or "—",
                    ", ".join(item.get("flight_ids", [])) or item.get("fr24_id") or "—",
                )
                if needle and needle not in " ".join(map(str, values)).casefold():
                    continue
                filtered.append((icao24, values))
            sorting = self.aircraft_table.isSortingEnabled()
            self.aircraft_table.setSortingEnabled(False)
            self.aircraft_table.setRowCount(len(filtered))
            for row, (icao24, values) in enumerate(filtered):
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(str(value))
                    cell.setData(Qt.ItemDataRole.UserRole, str(icao24))
                    self.aircraft_table.setItem(row, column, cell)
            self.aircraft_table.setSortingEnabled(sorting)

        def _on_aircraft_table_selection(self) -> None:
            items = self.aircraft_table.selectedItems()
            if not items:
                return
            icao24 = str(items[0].data(Qt.ItemDataRole.UserRole) or "").strip().upper()
            aircraft = self._aircrafts.get(icao24, {})
            flight_ids = [str(value) for value in aircraft.get("flight_ids", [])]
            for flight_id in flight_ids:
                if flight_id not in self._flights and self.flight_repository is not None:
                    try:
                        flight = self.flight_repository.get_optional(flight_id)
                        if flight is not None:
                            self._flights[flight_id] = self._flight_payload(flight)
                    except Exception:
                        continue
            candidates = [self._flights[value] for value in flight_ids if value in self._flights]
            candidates.sort(key=lambda item: str(item.get("last_seen") or item.get("first_seen") or ""), reverse=True)
            if candidates:
                self._select_flight(str(candidates[0].get("fr24_id")))
                self.tabs.setCurrentIndex(0)
                return
            values = {
                "fr24_id": "—", "icao24": icao24, "callsign": "—",
                "flight_number": "—", "registration": aircraft.get("registration"),
                "aircraft_type": aircraft.get("aircraft_type"), "route": "—",
                "altitude": "—", "speed": "—", "track": "—",
                "vertical_speed": "—", "squawk": "—", "on_ground": "—",
                "country_of_reg": aircraft.get("country_of_reg"),
                "aircraft_description": aircraft.get("aircraft_description"),
                "flight_count": len(flight_ids),
                "last_seen": aircraft.get("last_seen"),
            }
            for key, value in values.items():
                self.detail_labels[key].setText("—" if value is None or value == "" else str(value))
            self.tabs.setCurrentIndex(0)

        def _set_runtime_status(self, status: str) -> None:
            self.statusBar().showMessage(f"Состояние: {status}")

        def closeEvent(self, event) -> None:
            if self._retention_busy or self._backup_busy or self._analysis_busy:
                QMessageBox.warning(
                    self, "Обслуживание архива",
                    "Дождитесь завершения операции с архивом, анализом или резервной копией.",
                )
                event.ignore()
                return
            self._unsubscribe()
            if self.application_core is not None:
                if not self.application_core.stop(timeout=10):
                    self._unsubscribe = self.event_bus.subscribe("*", self._relay.received.emit)
                    QMessageBox.warning(
                        self, "Остановка",
                        "Сборщик ещё выполняет активную операцию. Закрытие отменено.",
                    )
                    event.ignore()
                    return
            event.accept()
