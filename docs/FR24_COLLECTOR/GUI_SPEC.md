# FR24 Collector — GUI specification

Статус: проект интерфейса. Основной выбор пользователя — **онлайн-карта**. Технологический вариант Qt WebEngine + Leaflet предварительный, provider ещё не выбран.

## 1. Главное окно

Разделы верхней навигации:
1. Radar
2. Flights
3. Aircraft
4. History
5. Analysis
6. Settings

Radar layout:
- слева список Flight с поиском и фильтрами;
- центр/справа интерактивная онлайн-карта;
- снизу или в док-панели карточка выбранного Flight;
- footer со статусом LiveFeed, временем последнего обновления, логами/ошибками.

Панели изменяют размер, скрываются и восстанавливаются. Состояние окон и панелей сохраняется.

## 2. Обновление GUI

- LiveFeed не должен сбрасывать выбранный Flight.
- Сохранять scroll position и сортировку списка.
- Сохранять map center/zoom при обновлении.
- Обновлять только изменившиеся строки/маркеры.
- При временной потере сети показывать last-known values и возраст данных.
- Пропавший из одного feed Flight не удаляется из GUI/архива.
- GUI не блокируется сетью, декодером или записью архива.
- Фоновые потоки не меняют Qt widgets напрямую.

## 3. Radar и online map

Предварительная технология: PySide6 + Qt WebEngine + Leaflet.

Map layers:
- AircraftLayer;
- RouteLayer;
- AirportLayer;
- RadarAreaLayer.

Функции:
- aircraft markers, ориентированные по track;
- подписи callsign/flight number;
- selected aircraft highlight;
- маршруты и точки начала/назначения;
- radar areas;
- zoom, pan, center on aircraft/area;
- show/hide layers;
- provider/style selection;
- tile cache size/clear.

Map provider должен быть выбран после проверки terms, attribution, tile usage policy, rate limits, offline/cache rules и коммерческого использования. Не делать массовое скачивание tiles, если это запрещено provider policy.

При offline доступны только закэшированные тайлы. Не обещать полноценную офлайн-карту.

## 4. Flights table

Предлагаемые колонки:
- FR24 ID;
- callsign;
- flight number;
- ICAO24;
- registration;
- aircraft type;
- origin;
- destination;
- altitude;
- ground speed;
- track;
- vertical speed;
- squawk;
- on_ground;
- last_seen;
- status.

Функции:
- поиск по FR24 ID/callsign/flight_number/ICAO24/registration;
- фильтры active/stale/incomplete/conflict/no ICAO24;
- фильтр аэропортов, altitude, speed;
- сортировка по любому доступному столбцу;
- show/hide/reorder/resize columns;
- сохранить выбор и прокрутку;
- double-click открывает Flight detail;
- export selected/all filtered records.

Идентификаторы не смешивать в одном поле модели. Поиск может принимать любой из них, но результаты должны показывать тип совпадения.

## 5. Data quality indicators

Цвета качества поля:
- green — verified;
- yellow — indirect/partial;
- red — conflict;
- gray — missing/unknown.

Качество данных не смешивать со статусом Flight (ACTIVE/STALE/COMPLETED).

При открытии поля показывать:
- value;
- source;
- confidence;
- observed_at;
- updated_at;
- prior values/conflict history, если доступно.

## 6. Flight detail

Секции:
- Identification: FR24 ID, callsign, flight number, ICAO24;
- Aircraft: registration/type/description;
- Route: origin/destination/diverted_to;
- Position: lat/lon, altitude, speed, track, vertical speed, squawk, on_ground;
- Time: first_seen/last_seen/last_position_time;
- Schedule and progress;
- Flight plan;
- Track history;
- Data provenance and conflicts.

Показывать только полученные значения; не подставлять выдуманные данные.

## 7. Aircraft list/detail

Aircraft list search:
- ICAO24;
- registration;
- aircraft type;
- country of registration.

Aircraft detail:
- ICAO24;
- registration;
- type/description/manufacturer;
- country_of_reg;
- images and copyright;
- linked flights;
- track/flight history;
- data history;
- identity conflicts.

Связанные Flight — только по подтверждённому ICAO24. Registration/callsign alone не создают связь.

## 8. History

Search by FR24 ID/callsign/flight number/ICAO24/registration. Filters:
- UTC date/time range;
- origin/destination;
- aircraft type;
- registration.

Playback:
- play/pause;
- timeline scrub;
- 1x/2x/5x/10x/30x;
- current UTC timestamp;
- current position/altitude/speed/track;
- map follows aircraft;
- gaps are visible, not silently connected.

LiveFeed track, PositionBuffer, and FlightDetails trail must retain source labels and not be silently merged into one continuous line.

Export: CSV, JSON, GeoJSON.

## 9. Analysis

Analysis uses local archive only; no extra FR24 requests for charts.

Sections:
- flight counts and activity;
- aircraft type distribution;
- airports/routes;
- altitude/speed/vertical speed;
- track distribution;
- data completeness;
- source/conflict quality;
- network/collector health.

Filters apply consistently across all charts and tables. Percentages use a clearly defined eligible denominator.

## 10. Settings

### General
Language, theme, startup, tray, exit confirmation, restore window.

### FR24
LiveFeed interval, timeout, bounded retries, connection settings.

### Radar
Center, radius, multiple areas, filters, per-area schedule.

### Network
Timeout, retry/backoff, rate limits, area scheduling, diagnostics.

### Enrichment
Enable FlightDetails, concurrency, success/not-found/error TTL, candidate priority, trail/images options.

### Map
Provider, style, initial center/zoom, labels, routes, airports, tile cache limit, clear cache.

### Archive
Track retention days/unlimited, size limits, separate raw BIN/track policies, manual cleanup, protected flights, active-flight protection, estimate before delete.

### Backups
Enable, full/partial mode, daily/weekly/manual schedule, copies count, include captures toggle, integrity check, restore.

### GUI
Columns, panels, font scale, UTC display, saved layout.

### Logs
Category/level/time filters, export, diagnostics, retention.

All settings are stored in config/settings.json (except credentials/secrets, which must not be stored in plaintext settings).

## 11. Usability and safety

- Destructive cleanup requires preview and confirmation.
- Restore requires backup of current state first.
- No hidden automatic deletion.
- Long-running operations show progress and can be cancelled safely.
- Errors show actionable category and log reference.
- No placeholder values may be presented as real flight data.
