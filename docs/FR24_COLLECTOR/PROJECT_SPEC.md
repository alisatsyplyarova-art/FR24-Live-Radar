# FR24 Collector — техническая спецификация

Статус: архитектурный проект. Документ фиксирует подтверждённые решения и отдельно обозначает вопросы, которые ещё нельзя считать окончательно утверждёнными.

## 1. Назначение и границы

FR24 Collector — Windows desktop application для получения FR24 LiveFeed, декодирования данных, ведения моделей Aircraft/Flight, сохранения истории треков, просмотра на онлайн-карте и анализа архива.

Целевые ОС: Windows 10/11 x64. Предполагаемый GUI framework: Python + PySide6. Итоговый формат распространения и сборщик EXE уточнить перед этапом упаковки.

Не входит в текущую работу:
- изменение ESP32 firmware;
- изменение или объединение изолированного проекта FR24-DimaD16-Test;
- публикация HAR/cookies/auth и пользовательских runtime secrets;
- внедрение SQL/SQLite или иной СУБД;
- автоматическое слияние Aircraft по callsign или registration;
- автоматическое объявление Flight завершённым только из-за исчезновения из одного ответа LiveFeed.

## 2. Архитектурные принципы

1. GUI не выполняет FR24 HTTP-запросы напрямую.
2. Network, Decoder, Domain, Archive и GUI — независимые слои.
3. LiveFeed имеет приоритет перед фоновым FlightDetails enrichment.
4. Текущая позиция, история трека и FlightDetails trail — разные наборы наблюдений.
5. Каждое значение поля имеет provenance: источник, достоверность и время наблюдения.
6. Неизвестные значения не подменяются предположениями.
7. Сбой одного подсистемного компонента не должен уничтожать данные других.
8. Все даты и времена внутри приложения хранятся в UTC.
9. Постоянное хранение — обычные файлы JSON, JSONL, BIN, LOG; без БД.
10. Конфигурация, глубина архива и лимиты хранения доступны через GUI.

## 3. Доменная модель

### 3.1 Aircraft — физический самолёт

Primary identity: проверенный ICAO24 (24-bit address), нормализованный как строка из шести hex-символов.

Основные поля:
- icao24;
- registration;
- aircraft_type;
- aircraft_description;
- manufacturer (если получен из источника);
- country_of_reg;
- aircraft_age / MSN, если доступны;
- images: url, copyright, thumbnail, medium, large, sideview;
- связанный список FR24 Flight ID;
- first_seen, last_seen;
- field_metadata.

### 3.2 Flight — конкретный рейс

Primary identity: FR24 ID, хранить строкой.

Основные поля:
- fr24_id;
- aircraft_icao24 (nullable);
- callsign;
- flight_number;
- origin, destination, diverted_to;
- latitude, longitude;
- altitude_ft, ground_speed_kt, track_deg, vertical_speed_fpm;
- squawk, on_ground;
- first_seen, last_seen;
- last_position_time, last_livefeed_update, last_details_update;
- schedule, progress, flight_plan, status (если получены);
- field_metadata.

ICAO24, registration, callsign и flight_number — разные идентификаторы. Flight может существовать без связанного Aircraft. Один Aircraft может быть связан с несколькими Flight.

### 3.3 TrackPoint

Отдельная точка истории:
- fr24_id;
- timestamp (UTC);
- latitude, longitude;
- altitude_ft;
- ground_speed_kt;
- track_deg;
- vertical_speed_fpm;
- on_ground (если доступно);
- FR24 data_source;
- acquisition_source;
- confidence;
- raw_value / raw reference, когда доступно.

Дедупликация по fr24_id + timestamp. Если для одного timestamp приходят разные координаты, конфликт фиксируется, а не скрывается молчаливой перезаписью.

### 3.4 FieldMetadata

Для каждого значимого поля:
- value;
- source — acquisition source (LiveFeed, ExtraFlightInfo, FlightDetails и т.п.);
- confidence: verified / high / medium / low / unknown;
- observed_at;
- updated_at;
- raw_value, если есть.

Важно различать acquisition_source приложения и FR24 DataSource (ADSB, MLAT, FLARM, ESTIMATED, SATELLITE и др.).

## 4. Правила идентификации и merge

- Aircraft связывается с Flight только по валидному проверенному ICAO24.
- Callsign не является ключом самолёта или рейса.
- Registration сама по себе не разрешает автоматическое объединение Aircraft.
- При противоречивых ICAO24 связь помещается в конфликт/проверку; merge запрещён.
- null/empty не затирает хорошее значение.
- Старое наблюдение не перезаписывает более новое без специального правила.
- Более авторитетный источник может заменить менее авторитетный; матрица приоритетов пока OPEN.
- Невалидные значения отклоняются и логируются.
- История конфликта сохраняется.

## 5. Flight lifecycle

Предлагаемые состояния Flight:
- NEW;
- ACTIVE;
- STALE;
- COMPLETED;
- UNKNOWN.

Состояние сетевого подключения отдельно:
- STOPPED;
- CONNECTING;
- ONLINE;
- RECONNECTING;
- ERROR.

Правила:
- отсутствие Flight в одном LiveFeed response не означает завершение;
- повторное появление того же FR24 ID продолжает существующий Flight;
- on_ground сам по себе не доказывает COMPLETED;
- COMPLETED выставляется только при надёжном явном свидетельстве FR24 или согласованном наборе подтверждений;
- после рестарта архивные Flight восстанавливаются, но не считаются автоматически активными;
- cache TTL, active/stale timeout и archive retention — три разные политики.

## 6. Track history

Хранить независимо:
1. Live position — последнее валидное положение в Flight.
2. Track history — накопленные наблюдения LiveFeed/PositionBuffer.
3. FlightDetails trail — отдельный источник исторической траектории.

Не объединять разные источники в одну непрерывную линию без маркировки. Разрывы наблюдений должны быть видимы в History. Старые точки можно добавлять в историю, но они не должны заменять latest position.

## 7. Внутренняя архитектура

Предлагаемые пакеты/компоненты:
- app / ApplicationCore;
- gui;
- core.models;
- core.lifecycle;
- core.merge;
- core.events;
- network.transport;
- network.scheduler;
- network.retry;
- network.enrichment;
- decoder;
- map;
- archive;
- history;
- analysis;
- backup;
- logging;
- config.

### Ответственность
- ApplicationCore: жизненный цикл приложения и координация.
- NetworkEngine: HTTP/2 transport.
- LiveFeedScheduler: расписание radar areas.
- EnrichmentScheduler: очередь FlightDetails.
- Decoder: gRPC-Web/Protobuf decode.
- DomainEngine: Aircraft/Flight/TrackPoint.
- MergeEngine: provenance, freshness, conflicts.
- ArchiveEngine: JSON/JSONL/BIN и recovery.
- MapEngine: онлайн-карта, tiles, layers.
- HistoryEngine: поиск и playback.
- AnalysisEngine: аналитика по локальным данным.
- BackupManager: backup/restore.
- LogManager: категории логов и диагностика.

### EventBus

Предлагаемые события:
- LiveFeedReceived;
- FlightUpdated;
- AircraftUpdated;
- TrackPointAdded;
- FlightLinkedToAircraft;
- DataConflictDetected;
- NetworkStatusChanged;
- ArchiveError;
- EnrichmentCompleted.

Событие должно иметь event_id, event_time UTC, entity_id, event_type и компактный payload. Не передавать целые модели при каждом изменении одного поля без необходимости.

## 8. Потоки и очереди

GUI работает только в главном Qt thread. Сеть, декодирование, архив, enrichment и тяжёлая аналитика — в фоновых worker/thread pools. Фоновые потоки не изменяют Qt widgets напрямую; используют сигналы/слоты или безопасный event bridge.

Очереди ограничены по размеру. При накоплении ArchiveWriter queue система показывает backlog и предупреждает о риске нехватки ресурсов; молчаливая потеря TrackPoint запрещена.

Обновления одного Flight сериализуются. FlightDetails не должен перезаписывать более свежую LiveFeed position.

## 9. Онлайн-карта

**УТВЕРЖДЕНО:** основная карта онлайн.

Предварительный технологический вариант: Qt WebEngine + Leaflet. Провайдер тайлов пока не выбран; до фиксации проверить terms, attribution, rate limits, caching policy и коммерческие условия.

Слои:
- AircraftLayer;
- RouteLayer;
- AirportLayer;
- RadarAreaLayer.

MapEngine отделён от доменной модели и NetworkEngine. Локальный tile cache ограничен настройкой. Кэш карты не смешивается с архивом Flight. При отсутствии интернета доступны только ранее закэшированные тайлы; полноценный offline basemap пока не обещан.

## 10. Аналитика

Analysis использует локальный архив и не создаёт дополнительные FR24 requests ради графиков.

Предусмотреть:
- число рейсов/самолётов;
- аэропорты и направления;
- распределение altitude/speed/vertical speed;
- типы самолётов;
- полноту полей;
- provenance/conflicts;
- сетевую статистику коллектора.

Метрики качества считать только по применимым записям, а не по общему числу всех полей.

## 11. Логирование и безопасность

Категории:
- collector;
- network;
- decoder;
- enrichment;
- archive;
- application.

Уровни DEBUG/INFO/WARNING/ERROR/CRITICAL.

Запрещено записывать в логи HAR cookies, Authorization, токены, пароли и секретные заголовки. Raw captures — отдельная опция хранения, не лог.

## 12. Открытые решения

Не считать утверждёнными до проверки:
- точные лимиты запросов FR24 и безопасные интервалы;
- матрица приоритетов источников для каждого поля;
- границы валидации отдельных полей;
- TTL и stale/completed thresholds;
- максимальная параллельность FlightDetails;
- provider онлайн-карты;
- точные размеры tile cache и archive;
- схема manifest/index и формат миграций;
- финальный EXE packager и способ обновления приложения.

## 13. Статус реализации

Этот раздел отражает первоначальный статус на момент создания спецификации и больше не является текущим статусом. На 2026-12-13 актуальная сводка находится в [HANDOFF_2026-12-13.md](HANDOFF_2026-12-13.md).

На текущем этапе:
- новая архитектура реализована в изолированном пакете `fr24_collector/`;
- GitHub Actions подтверждает 178 passing tests на кодовом commit `9bde437c208b808cccf319a60074c2615e84ae78`;
- Windows one-file EXE build, 6-second smoke-test и artifact upload успешны (run `49097804918`);
- текущая feature branch содержит последующие documentation-only commits;
- `main` не изменялся;
- clean-machine Windows 10/11 validation и официальный Release ещё не выполнены.
