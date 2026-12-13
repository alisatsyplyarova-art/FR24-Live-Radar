# FR24 Collector — журнал разработки

## 2026-12-13 — создание рабочей ветки

Ветка: `feature/fr24-collector-architecture`  
Основа: `main` на commit `495255c166e1046ed1bcc0ed8a5315ea07519c79`.

Пользователь явно разрешил в этой ветке самостоятельно изменять исходники без дополнительных запросов. Это разрешение относится к рабочей ветке Collector. Оно не разрешает менять `main`, сливать ветку, удалять посторонние проекты, публиковать секреты или изменять ESP32 firmware.

## Добавлена архитектурная документация

- `README.md` — индекс восстановления контекста.
- `PROJECT_SPEC.md` — доменная и системная архитектура.
- `NETWORK_AND_SCHEDULER.md` — network policies и очереди.
- `GUI_SPEC.md` — требования к интерфейсу.
- `DATA_FORMATS_AND_ARCHIVE.md` — file storage, recovery, retention.
- `IMPLEMENTATION_PLAN.md` — roadmap и DoD.

## Начальная реализация

Добавлены:
- `fr24_collector/core/models.py`: Aircraft, Flight, TrackPoint, FieldValue, enums, UTC/ICAO24 validation.
- `fr24_collector/core/identity.py`: безопасная связь Flight→Aircraft только при совпадающем ICAO24; конфликт не объединяет сущности.
- `fr24_collector/core/lifecycle.py`: ограниченные переходы Flight lifecycle; COMPLETED требует явного подтверждения и фиксирует completed_at.
- `fr24_collector/core/merge.py`: provenance-aware merge; источник-приоритет передаётся явно на уровне поля, конфликты сохраняются.
- `fr24_collector/config/settings.py`: versioned JSON settings, validation, secret-key rejection, atomic save.
- `config/settings.example.json`: безопасный пример настроек без секретов.
- `fr24_collector/archive/json_store.py`: atomic JSON write, previous version backup, append/read JSONL with strict integrity checks.
- `fr24_collector/archive/serialization.py`: schema v1 serialization/deserialization for Aircraft, Flight, TrackPoint and FieldValue metadata.
- `fr24_collector/archive/repositories.py`: file-backed Aircraft/Flight repositories and append-only TrackRepository with timestamp deduplication and separate conflict JSONL.
- `tests/`: unit tests моделей, identity/lifecycle/merge, settings, JSON/JSONL repositories, manifest/index rebuild, network policies, radar area scheduling, enrichment queue, gRPC trailers and LiveFeed orchestration.
- `.github/workflows/fr24-collector-tests.yml`: запуск unittest на push в рабочую ветку и PR в main.

## Важные ограничения текущей реализации

1. Это начальный каркас, не готовое приложение.
2. Новые модели пока не сериализуются в полноценные versioned Aircraft/Flight documents; это следующий этап.
3. JSONL reader пока строго сообщает о неполной последней строке; автоматическое quarantine/recovery ещё не реализовано.
4. JSON backup создаётся при последующем обновлении существующего файла; политика retention backup пока не реализована.
5. File locks защищают потоки одного процесса, но не координируют несколько процессов.
6. Settings migration между schema versions пока не реализована; неизвестная версия отклоняется.
7. HTTP/2 transport, schedulers, enrichment, GUI и map provider ещё не реализованы.
8. GitHub Actions workflow добавлен, но результат выполнения должен быть проверен после завершения push/commit sequence.

## Проверки

- Источники старого проекта просмотрены: `.gitignore`, `requirements.txt`, `model.py`, `feed_decoder.py`, `grpc_web.py`, `live_collector.py`, `track_export.py`.
- Подтверждено, что существующий root-level код — исследовательский/старый collector; он оставлен без изменений.
- GitHub Actions run #5 для commit `c5856f9d047ca60e2f1ad818dfb20d80daf260df` завершился успешно: job `unit-tests`, conclusion `success`.
- CI для commit `a17d9af233bc0546319f88d23bf0d33b7b1e3e41` завершился успешно.
- CI для commit `130ac766bff3cc5702655be313ef4e3df4ff0970` прошёл шаг `Run standard-library unit tests` успешно.
- CI для commit `037a56ec9fd85bf1a85ab0305c547aee78381543` прошёл шаг `Run standard-library unit tests` успешно; все шаги job завершены успешно при последней проверке.
- При добавлении transient gRPC retry fixture два промежуточных CI запуска выявили некорректно экранированный тестовый байт; fixture исправлена явным `bytes([0x80])`. Финальный CI для commit `e2422ec4eac36b899b5365164e45d56274728d73` прошёл unit-test step успешно.
- Run: https://github.com/alisatsyplyarova-art/FR24-Live-Radar/actions/runs/49088906752
- CI подтверждает прохождение текущих standard-library unittest. Локальный запуск в Windows в этой сессии не выполнялся.
- Секретные HAR/cookies/runtime config не добавлялись.
- `main` не изменялась.

## Правило обновления журнала

После каждого логически завершённого этапа добавлять:
- список изменённых файлов;
- краткое назначение;
- commit SHA;
- проверки и их фактический результат;
- известные ограничения;
- следующий конкретный шаг.

## Следующий этап

Следующий этап: устойчивость архива (crash recovery/quarantine, ArchiveWriter/backpressure), затем полноценные LiveFeed/FlightDetails schedulers и интеграция transport с decoder.

## Network foundation — ограничения

- HTTP/2 transport, HAR template loader и LiveFeed executor реализованы раздельно; end-to-end wiring в scheduler ещё не завершён.
- RateLimiter пока задаёт общий минимальный интервал, не token-bucket и не динамический budget.
- Radar area scheduler выбирает due area; геометрическое объединение/разделение зон пока не реализовано.
- EnrichmentQueue реализована только в памяти; persistent queue, lease recovery и восстановление после restart ещё не реализованы.
- LiveFeedExecutor проверяет HTTP status и gRPC trailer/status до возврата успешного результата; транспортный слой остаётся низкоуровневым.

## Текущие ограничения сетевой интеграции

- LiveFeedExecutor пока получает URL/body/headers извне; загрузчик HAR и построитель body для RadarArea реализованы отдельно, но их end-to-end wiring в scheduler ещё не завершён.
- gRPC-Web compressed data frames явно отклоняются, пока декомпрессия не исследована и не протестирована.
- Decoder bridge возвращает legacy Feed/FeedResponse; не связывает их с доменными Aircraft/Flight, поскольку соответствие внутреннего Feed ID с ICAO24/FR24 ID нельзя предполагать.
- EnrichmentQueue поддерживает optional JSON persistence: pending jobs, TTL cache, retry schedule и восстановление interrupted running jobs. Distributed/multi-process leases ещё не реализованы.

## Latest branch checkpoint

- Branch HEAD на момент записи этого checkpoint: `d818deeb75b2a08bd74d9a0f5f5b0c14e42fd63f`.
- `main` HEAD по последней проверке остался `495255c166e1046ed1bcc0ed8a5315ea07519c79`.
- Новые исходники находятся в `fr24_collector/`, тесты — в `tests/`; legacy root modules не переписывались.
- GitHub Actions run `49090455430` для commit `8e7f92d6fe0df2b4b3c75c3b7161d1672ac64eb5` завершился успешно: standard-library unit tests passed. Более поздние проверки перечислены в последующих разделах.
- Два промежуточных commit с ошибкой IndentationError в `enrichment.py` и последующей неполной правкой не считаются успешными; исправление проверено последующим CI.

## Enrichment queue hardening — 2026-12-13

- Исправлено устаревшее heap entry: при повторной постановке того же FR24 ID старый priority entry больше не может захватить новое задание.
- Отложенное задание с будущим `next_attempt_at` больше не блокирует готовые задания меньшего приоритета.
- TTL проверяются на конечность и неотрицательность.
- Добавлены регрессионные тесты для stale priority entries, delayed jobs и negative TTL.
- Проверка: GitHub Actions run `49090202996`, commit `496fc08da75014a40c4b0b28a0acd30ac456b66c`, success.

## Archive crash recovery — 2026-12-13

- Добавлена `recover_jsonl_tail()` в `fr24_collector/archive/json_store.py`.
- При оборванной последней записи исходный файл сначала копируется в `archive/quarantine` (или переданный quarantine path), копия проверяется по SHA-256; только после этого исправленная версия атомарно заменяет оригинал.
- Валидная последняя JSON-запись без завершающего newline сохраняется и получает newline; повреждённый неполный хвост удаляется только после backup.
- Повреждение любой завершённой строки считается middle corruption: восстановление прекращается, оригинал не изменяется.
- `TrackRepository.append()` автоматически вызывает recovery перед чтением и добавлением точки.
- Добавлены тесты восстановления torn tail, сохранения оригинала, запрета исправления middle corruption и сквозного восстановления при append.
- Проверка: GitHub Actions run `49090455430`, commit `8e7f92d6fe0df2b4b3c75c3b7161d1672ac64eb5`, success.

## ArchiveWriter and decoder provenance — 2026-12-13

- Added `fr24_collector/archive/writer.py`: one background writer thread, bounded queue, Future results, explicit `ArchiveBackpressureError`, flush and close lifecycle. Failed writes are surfaced through the corresponding Future; tasks are not silently dropped.
- Added tests for persisted Aircraft/Flight/Track writes, flush/close, operation exceptions and bounded queue backpressure.
- Fixed legacy `feed_decoder.build_track()`: `TrackPoint.source_frame` now receives `SourceRef.frame_index`, not `http_record_index`. Added regression test with deliberately different indexes.
- Hardened `RadarArea` validation against NaN/Infinity and invalid retry delays.
- Verification: GitHub Actions run `49090660810` for commit `d818deeb75b2a08bd74d9a0f5f5b0c14e42fd63f` passed; prior decoder/area commits also passed their unit-test runs.
- Known limitation: ArchiveWriter currently serializes calls into existing file repositories; crash recovery for track JSONL is implemented, but full backup/restore, archive retention and cross-process file locking remain incomplete.

## Persistent enrichment queue — 2026-12-13

- Добавлен `fr24_collector/archive/enrichment_queue_store.py`: schema-versioned JSON state через atomic JSON writer.
- `EnrichmentQueue` принимает optional `state_store`; pending jobs, attempt count, retry time и result TTL переживают перезапуск.
- Jobs, сохранённые как `running` на момент аварии, при восстановлении переводятся в `pending`, поскольку завершение запроса не подтверждено.
- Сохранение выполняется при enqueue/claim/retry/complete. При ошибке persistence критические изменения очереди откатываются в памяти.
- Добавлены тесты восстановления pending/running jobs, TTL и retry schedule, invalid schema и rollback при ошибках сохранения.
- Проверка: GitHub Actions run `49090920595` для commit `0d60aa7addc459067ffdadabbd19895ce3458e1f` — unit-test step success.
- Ограничение: очередь рассчитана на один процесс приложения; межпроцессная координация/lease locking не реализованы и не заявляются.

## HAR LiveFeed request builder correction — 2026-12-13

- Сверена реализация с `FR24_Standard_API/main.py`, `fr24lib/live_feed.py` и `test_har_builder.py` из исследовательской ветки `docs/ai-handoff-2026-12-02`.
- Удалён ошибочный подход с фиксированной длиной HAR template 70 байт и заменой координат по абсолютным offsets.
- Новый `har_template.py` проверяет gRPC-Web request frame, разбирает protobuf wire fields, обновляет nested `LiveFeedRequest.bounds`, выставляет `field_mask.paths = [flight, reg, route, type]`, сохраняет неизвестные поля и остальные настройки запроса без изменений.
- HAR loader по-прежнему оставляет только allowlisted headers; Cookie и Authorization не переносятся.
- Тесты теперь используют protobuf wire fixture переменной длины, проверяют сохранение неизвестных полей/settings, field mask, base64 HAR и frame length.
- Два промежуточных CI запуска выявили ошибку экранирования zero-byte frame flag и старые fixture expectations; исправлены. Финальная проверка: GitHub Actions run `49091231062`, commit `f1368b96e4a931e0d9aa9c274fcc07e273a9a7b2`, success.
- Ограничение: HAR body layout проверяется на protobuf wire-level synthetic fixture; реальный пользовательский HAR остаётся локальным секретным артефактом и в Git не добавляется. До первого реального запуска Collector нужно проверить template на локальной копии HAR без сохранения исходного HAR в репозитории.

## LiveFeed → domain model integration foundation — 2026-12-13

- `feed_decoder.py` теперь извлекает поля Flight.track (4), altitude (5), speed (6), on_ground (10); signed int32 значения сохраняются со знаком.
- Исправлен `TrackPoint.source_frame`: используется frame_index, а не HTTP request index.
- `fr24_collector/decoder/livefeed.py` отдельно декодирует LiveFeedResponse.selected_flight_list (field 3); выбранные записи не теряются из-за ограничений старой FeedResponse модели.
- `fr24_collector/decoder/extra_flight_info.py` разбирает проверенную схему ExtraFlightInfo: flight number, registration, route, type, squawk, vertical speed, country, schedule, EMS, ICAO24, operator и availability flags; zero-valued present fields сохраняются.
- `fr24_collector/decoder/domain_adapter.py` создаёт Flight по FR24 ID, Aircraft только при валидном 24-bit ICAO address, связывает их только по совпадающему ICAO24, создаёт TrackPoint и provenance для полей.
- FR24 DataSource enum сохраняется отдельно от AcquisitionSource. ICAO24 provenance хранится с Confidence.VERIFIED и raw decimal address в Aircraft и Flight.
- `Aircraft`/`Flight` JSON serialization расширена для metadata ICAO24; добавлены round-trip тесты.
- Проверка: GitHub Actions run `49091877819` для commit `eabf82b279f3a59ddf76088fe4cc3222e9c2ef73` завершился успешно (unit-test step success).
- Ограничение: FlightDetails enrichment пока не адаптирован к доменной модели; расписание/EMS parsed из LiveFeed ExtraFlightInfo, но не все эти дополнительные поля ещё представлены в UI/export schema.

## FlightDetails executor and domain enrichment — 2026-12-13

- Добавлен `fr24_collector/network/flight_details_executor.py`: отдельный FlightDetails HTTP/gRPC executor использует общий RateLimiter/RetryManager, Retry-After, bounded retry, немедленную остановку на 401/403 и отдельный FlightNotFound path.
- `fr24_collector/decoder/flight_details.py` строит typed FlightDetailsRequest и декодирует полный FlightDetailsResponse без generated-code runtime dependency; сохраняет AircraftInfo/images, ScheduleInfo, FlightProgress, ExtendedFlightInfo, FlightPlan, TrailPoint и PositionBuffer.
- Проверяются gRPC trailer, единственный DATA frame, порядок trailer/data, сжатие, grpc-status, ICAO24 24-bit range и совпадение response FR24 ID с запрошенным.
- `fr24_collector/decoder/flight_details_adapter.py` применяет enrichment к Flight/Aircraft, учитывает приоритеты полей, не даёт старым telemetry перезаписывать LiveFeed и не меняет ICAO24 при конфликте; создаёт точки из FlightTrail и PositionBuffer.
- Добавлены тесты request serialization, full/partial response, not-found, malformed/mismatched identity, HTTP/gRPC retries и domain merge.
- Проверки: GitHub Actions run `49092479595` (FlightDetails domain adapter) и run `49092302465` (executor) прошли.

## LiveFeed application service — 2026-12-13

- Добавлен `fr24_collector/services/livefeed_collector.py`: один вызов `run_once()` выбирает due RadarArea, строит protobuf request из HAR template, вызывает LiveFeedExecutor, декодирует обычные и selected feeds, объединяет их по FR24 ID, выполняет provenance-aware upsert и записывает Aircraft/Flight/TrackPoint через ArchiveWriter.
- Ordinary и selected записи теперь объединяются, а не заменяют друг друга целиком; уникальные точки обеих версий сохраняются.
- Существующие Flight/Aircraft читаются через `get_optional`; отсутствующий файл отличается от повреждённого. Повреждённый JSON не трактуется как пустой и не перезаписывается.
- Network failure обновляет scheduler backoff и публикует LiveFeedCycleFailed; archive errors фиксируются отдельно, без ложного статуса сетевой ошибки.
- Добавлены service tests: один цикл, selected/ordinary merge, track persistence, no due area, network failure, corrupt archive preservation.
- Проверка: GitHub Actions run `49093004963`, commit `970ebe1dcfb5645bf174ee9d61ba357ad5f77a32`, unit tests success.
- Ограничение: service предоставляет `run_once()`, но долгоживущий application loop, GUI lifecycle и остановка по событиям пока не подключены.

## FlightDetails enrichment worker service — 2026-12-13

- Добавлен `fr24_collector/services/flight_details_enrichment.py`: `enqueue_if_needed()`, `enqueue_active_flights()` и `run_once()` соединяют persistent EnrichmentQueue, FlightDetailsExecutor, domain adapter, file repositories, ArchiveWriter и EventBus.
- Успех сохраняет Aircraft/Flight/TrackPoint и закрывает очередь с success TTL; not-found использует отдельный not_found TTL; постоянные ошибки получают error TTL.
- Исчерпанные transient network/gRPC ошибки и archive/apply failures возвращаются в persistent очередь с bounded exponential delay; interrupted running jobs при рестарте уже восстанавливаются как pending.
- ICAO24 конфликт записывается в Flight; существующая связь не перезаписывается, конфликтующий Aircraft не сохраняется как связанный.
- Добавлены тесты успешного обогащения, not-found, gRPC retry, transport retry, ICAO conflict и записи треков.
- Проверка: GitHub Actions run `49093246098`, commit `97c088b4980c0fde33531b2670683d3a10f22cbe`, завершился success; unit-test step passed.
- Ограничение: service предоставляет `run_once()`; постоянный worker loop, shutdown coordination и автоматический сбор кандидатов из LiveFeed service пока не соединены в ApplicationCore.

## ApplicationCore lifecycle — 2026-12-13

- Добавлен `fr24_collector/core/application.py`: запускает независимые LiveFeed и FlightDetails worker threads, управляет состояниями STARTING/RUNNING/STOPPING/STOPPED/ERROR, polling, error backoff и worker diagnostics.
- Graceful stop устанавливает stop event, ожидает завершения активных `run_once()` вызовов и только после остановки worker threads закрывает переданные resources (например ArchiveWriter и HTTP transport).
- При истечении stop timeout состояние остаётся STOPPING; ресурсы не закрываются под работающими потоками. Повторный stop может завершить shutdown после возврата активного запроса.
- ApplicationCore публикует события изменения состояния и WorkerError; ошибки одного цикла не завершают worker loop.
- Добавлены тесты старта/остановки, повторного запуска без закрываемых ресурсов, восстановления после ошибки, timeout и закрытия ресурсов.
- Проверка: GitHub Actions run `49093532543`, commit `7cd345e3cec3dc55705bf91c8d69808c62bfe696`, success.
- Ограничение: ApplicationCore принимает уже сконфигурированные сервисы и closeables; создание сервисов из settings/HAR и GUI lifecycle ещё не подключены.


## GUI shell, settings and runtime wiring — 2026-12-13

- Создан новый PySide6 GUI shell: вкладки «Радар», «Рейсы», «Самолёты», «История», «Анализ», «Настройки». Старый GUI не переносился.
- Вкладка «Радар» объединяет таблицу рейсов, Leaflet online map и панель выбранного рейса; предусмотрены выделение маркера/строки и отображение текущих треков.
- Добавлен MapWidget на Qt WebEngine с локальным cache tiles; карта использует HTTPS tile URL и явную атрибуцию. Провайдер по умолчанию — OpenStreetMap Standard; пользовательский HTTPS tile provider настраиваемый.
- В настройках GUI добавлены путь к локальному HAR, выбор HAR через диалог, редактирование/добавление/удаление областей радара, интервал, радиус, координаты, приоритет и включение области; конфигурация сохраняется в JSON.
- Добавлен `services/runtime.py`: загрузка настроек и локального HAR, создание файловых repositories, ArchiveWriter, общего RateLimiter/RetryManager, HTTP/2 transport, LiveFeed scheduler/executor/service, persistent enrichment queue и FlightDetails worker service.
- GUI при старте пытается создать runtime из сохранённой конфигурации; при ошибке показывает диагностическое сообщение и оставляет интерфейс доступным для исправления настроек. Запуск/остановка ApplicationCore подключены к кнопкам GUI.
- Обнаружен CI regression: генератор карты сериализовал © как JSON escape `\\u00a9`; браузер отображал знак правильно, но regression test требовал читаемую HTML-строку и literal attribution. Исправлено на JSON serialization с `ensure_ascii=False`, при этом HTML escaping атрибуции сохранён.
- Исправление: commit `a05270d811bad011a2d3432ff1c7805cfc7e3ea3` (`fix: preserve readable map attribution in generated HTML`).
- CI run для предшествующего commit `e09762552db83a220eb1344d1c5416606cb6cf6c` завершился failure ровно на `test_default_online_map_uses_https_tiles_and_visible_attribution`; остальные 140 тестов прошли. Новый CI после исправления должен подтвердить результат; до завершения run статус не считать зелёным.
- Проверки выполняются GitHub Actions; GUI не запускался на Windows в этой сессии, поэтому совместимость Qt WebEngine и фактическая отрисовка карты на целевой машине пока не подтверждены.
- Секреты HAR, Cookie и Authorization не добавляются в репозиторий. HAR читается локально, заголовки фильтруются allowlist.
- Текущий функциональный статус: сборщик можно конфигурировать и запускать из GUI; полноценные разделы History/Analysis, retention UI, backup/restore, экспортные экраны и Windows packaging ещё не реализованы.


## GUI CI regression closed — 2026-12-13

- CI run `49094546630` показал, что после исправления HTML-атрибуции остался устаревший тест: он ожидал строки `window.fr24Map.updateFlights`, хотя генератор корректно экспортирует API как объект `window.fr24Map = { updateFlights: ..., setTrack: ... }`.
- Исправлен тест на проверку фактических членов API объекта; runtime HTML не менялся. Commit: `ea7f4fa6cf7a6234adb24df75fe3cb6c99671f6f`.
- Добавлены тесты безопасного импорта необязательных desktop-модулей без установленного PySide6. Commit: `b31970009bb1fcadaf8252c308d5ecdef9ea77df`.
- GitHub Actions run `49094597398` для commit `b31970009bb1fcadaf8252c308d5ecdef9ea77df` завершился success: **145 tests passed**.
- Предыдущие failed runs относятся к устаревшему тестовому ожиданию; текущая вершина ветки прошла полный standard-library unittest workflow.
- Текущий branch checkpoint: `b31970009bb1fcadaf8252c308d5ecdef9ea77df`.
- Следующая работа: покрыть GUI-логику через тестируемые независимые модели/контроллеры, проверить сохранение настроек и lifecycle при ошибках старта/остановки, затем перейти к retention/backup/History.


## Runtime restart lifecycle — 2026-12-13

- Исправлен lifecycle GUI после остановки: ApplicationCore закрывает ArchiveWriter и HTTP transport при shutdown, поэтому повторно запускать тот же объект нельзя.
- После успешной остановки GUI теперь пересоздаёт runtime через factory из актуального JSON settings; Start снова доступен только после успешного создания новых ресурсов.
- Сравнение runtime-настроек расширено: изменение FR24 или radar config, а также enrichment config отмечает необходимость пересоздания runtime.
- Если новый runtime создать не удалось, сбор остаётся остановленным, Start отключён, причина показывается в статусной строке; приложение не использует уже закрытый transport.
- Commit: `a738b8986aaed60ecb61d1b92d82618290bf90c1`.
- GitHub Actions run `49094711837`: unit-test job завершился success; `145 tests passed`. На момент проверки job success, GitHub run metadata ещё показывал `in_progress`; полное workflow conclusion проверяется отдельно.
- Следующий этап: добавить проверяемую модель/контроллер настроек GUI, затем реализовать retention preview/cleanup и backup/restore.

## GUI, map and runtime factory — 2026-12-13

- `requirements-gui.txt`: optional PySide6 desktop dependency; `requirements-collector.txt`: HTTP/2 transport dependency.
- `fr24_collector/gui/map_html.py`: safe Leaflet HTML generator, HTTPS-only tile URL template, validation of attribution/center/zoom, escaped script terminators.
- `fr24_collector/gui/map_widget.py`: optional QtWebEngine widget, WebChannel flight selection, persistent disk HTTP cache, stable `FR24Collector` User-Agent, no persistent cookies.
- `fr24_collector/gui/main_window.py`: new window with Radar/Flights/Aircraft/History/Analysis/Settings tabs; split Radar table/map/detail panel; event relay marshals background events to Qt UI thread; table/map selection sync; initial archive load.
- `fr24_collector/gui/app.py` and `__main__.py`: GUI entrypoint. If HAR/areas are not configured, app opens in configuration mode; after saving, runtime can be created without restarting.
- Settings UI: HAR file picker, radar area add/update/remove, request interval, minimum global request interval, timeout, OSM/custom tile URL, attribution, map cache/zoom, track retention and max archive size.
- `fr24_collector/services/runtime.py`: factory wires sanitized HAR → shared HTTP/2 transport/rate limiter/retry → LiveFeed scheduler/executor/service → persistent enrichment queue → FlightDetails executor/service → ArchiveWriter → ApplicationCore. LiveFeed automatically queues flights missing key details.
- OSM Standard provisional default: visible attribution, stable User-Agent, browser HTTP cache, no prefetch/bulk download. Official policy: https://operations.osmfoundation.org/policies/tiles/. Public tile service is best-effort; custom HTTPS provider is configurable.
- GUI limitations: History and Analysis are placeholders; advanced filters, detailed provenance/conflict panels, full settings pages and Windows packaging remain pending.
- CI run `49094672387` for commit `b82b480e962d407e7671e5f9b5e1ce16adda79a4` passed all 145 standard-library tests. PySide6 runtime and visual interaction have not yet been launched on Windows in this session.


## Track retention, backup-first cleanup and scheduled maintenance — 2026-12-13

- Исправлена фактическая структура хранения runtime: Aircraft/Flight/Track repositories теперь используют `<data-root>/archive/{aircraft,flights,tracks}`, что соответствует спецификации. Enrichment queue хранится в `archive/enrichment_queue.json`.
- Добавлен `TrackRetentionManager`: preview и применение политики days/unlimited + max size; удаляются только старые/лишние записи из Track JSONL, Aircraft/Flight JSON и raw captures не затрагиваются.
- Активные Flight защищаются автоматически; дополнительно поддерживаются protected FR24 IDs. Повреждённые и незавершённые JSONL файлы пропускаются без изменений с предупреждением.
- Перед переписыванием каждый исходный JSONL сохраняется в `archive/backups/retention/<run-id>/`; копия проверяется по содержимому, замена выполняется атомарно. TrackRepository сериализует append/read и retention через maintenance lock.
- Добавлен `ArchiveMaintenanceService` и maintenance worker в ApplicationCore. Ежедневная очистка запускается только при явном включении `archive.auto_cleanup_enabled`; default — false. Ручной preview и подтверждаемая очистка доступны из GUI и выполняются в background thread.
- Настройки GUI сохраняют срок хранения, unlimited, лимит размера и явный opt-in на ежедневную автоочистку. Политика retention обновляется без перезапуска сетевого runtime.
- Исправлена поддержка `TrackRetentionManager.update_policy()`, используемая GUI при сохранении настроек.
- Добавлены тесты retention, сохранения оригиналов, защиты active flights, лимита размера, повреждённых файлов, ежедневного scheduler и explicit opt-in.
- GitHub Actions run `49095346686`, commit `cf52ff1f32ea7c0365b630703c78ec296b39193b`: **157 tests passed**, workflow success.
- Ограничение: лимит размера пока применяется к суммарному размеру Track JSONL, а не ко всему каталогу archive; raw captures и backup retention имеют отдельные будущие политики. Полноценное backup/restore проекта ещё не реализовано.

## Retention integration verification — 2026-12-13

- Automatic daily cleanup is opt-in (`archive.auto_cleanup_enabled=false` by default); the maintenance worker does not delete data unless explicitly enabled. Manual cleanup remains available with preview and confirmation.
- `CollectorRuntime` exposes `retention_manager` and `maintenance_service`; GUI policy changes are applied live under TrackRepository maintenance lock.
- Runtime factory passes the configured retention policy and opt-in flag. CI run `49095440901` / commit `ac1cdad945a34835e1aa95f866a044d8b663df9e`: 157 tests passed.


## Retention UI safety refinements — 2026-12-13

- Кнопка применения очистки теперь доступна только после успешного предпросмотра, если есть файлы для изменения.
- Диалог подтверждения показывает рассчитанное количество удаляемых точек и освобождаемый объём; ручная операция идёт через `ArchiveMaintenanceService.run_now()`, чтобы сдвинуть следующий ежедневный запуск.
- При изменении retention settings предыдущий preview инвалидируется; повторное применение требует нового расчёта.
- Устранён повторяющийся элемент auto-cleanup в настройках; осталась одна настройка с default off.
- Закрытие окна блокируется, пока выполняется фоновый preview/cleanup, чтобы не прервать файловую операцию.
- GitHub Actions run `49095600577`, commit `83c9a5abd2868b5b924d83e0eacb992c7b905cb4`: workflow success, **157 tests passed**.


## Verified backup/restore and GUI controls — 2026-12-13

- Реализован `BackupManager`: снимок категорий settings/archive и опционально captures/logs; manifest содержит schema version, file count, byte count, per-file size и SHA-256.
- Создание выполняется во временном каталоге; каждый файл сверяется с manifest до атомарной публикации готовой копии. Встроенные backup-каталоги исключаются из повторного backup; HAR, cookie/auth/token/secret файлы и symlink sources исключены.
- Проверка backup валидирует manifest, безопасные относительные пути, symlink containment, размер и SHA-256.
- Restore разрешён только после полной проверки backup, создаёт safety backup текущих данных, восстанавливает файлы через атомарную замену и не удаляет дополнительные текущие файлы. Восстановление требует остановленного сборщика; после операции GUI закрывается для перезапуска с восстановленными настройками.
- Snapshot barrier ArchiveWriter блокирует новые submissions и дожидается очереди записи; TrackRepository maintenance lock синхронизирует track writes/retention/backup. Restore держит согласованный snapshot lock и при создании safety backup.
- В GUI добавлены: создание backup (с необязательными captures/logs), проверка последней копии и выбор/восстановление копии; операции выполняются в background worker. Закрытие окна блокируется во время backup/restore/retention.
- Runtime exposes `backup_manager`; после остановки закрытого runtime GUI создаёт отдельный manager без закрытого writer для безопасной операции.
- GitHub Actions run `49095926273`, commit `fa4c0e58229fdfdadeb3596ec70c444cfd68d1d1`: **163 tests passed**, workflow success.
- Ограничения: GUI restore завершает работу приложения, пользователь запускает его повторно вручную; полный self-contained Windows package и clean-machine restore test ещё не выполнены.

## Backup and restore foundation — 2026-12-13

- `fr24_collector/archive/backup.py`: BackupManager supports settings/archive/captures/logs categories, excludes configured HAR, `.har`, `.env`, cookies/auth/secrets files, writes verified complete manifest with size/SHA-256 and atomically publishes snapshot directory.
- `verify_backup()` checks schema, completion, safe relative paths, symlinks, file sizes and hashes.
- `restore_backup()` refuses invalid snapshots, creates a safety backup first, atomically replaces listed files, preserves extra current files, and returns per-file errors. It never deletes unlisted files.
- `ArchiveWriter.snapshot_lock()` drains queued writes and blocks new submissions during backup; TrackRepository maintenance lock blocks concurrent track appends/retention.
- GUI backup workflow: create backup (captures/logs optional), verify latest, restore selected backup. Operations run off the Qt UI thread. Restore requires stopped collector and restarts the app after completion.
- Tests cover secret/HAR exclusion, integrity, restore safety, extra-file preservation, path traversal and writer queue barrier.
- GitHub Actions run `49095889503`, commit `78f77572748a1d146ee57c6f92919a2e2922925e`: **163 tests passed**.
- Limitations: backup retention/pruning not implemented; restore is merge-based and does not delete files absent from the snapshot; consistency assumes writes go through ArchiveWriter/TrackRepository locks.


## History UI and raw capture retention — 2026-12-13

- History tab is now functional: choose Flight by FR24 ID/callsign/flight number, filter by UTC interval, view ordered TrackPoints and play the route at 1x/2x/5x/10x/30x. The online map follows the historical coordinate during playback.
- Added CSV, JSON and GeoJSON exports; one-point GeoJSON uses Point geometry, multi-point tracks use LineString.
- Map bridge reports move/zoom changes back to Qt. Current center/zoom are preserved when the tile provider is reloaded; pending track and center operations survive initial page load.
- LiveFeed HTTP response bodies are saved unchanged as immutable BIN files before decode. JSON registry records relative path, SHA-256, size, capture timestamp, request index, processing status, decoder version and error state. Decoded result/cycle carries capture path and capture error.
- Added separate raw capture retention policy (days/unlimited). Only processed captures with matching SHA-256 are eligible; pending, failed, unknown, unsafe-path, symlink and hash-mismatched files are preserved. Deletion records a deleting state before unlink and then marks deleted.
- GUI exposes raw capture retention depth independently from track retention. Combined preview shows track rewrites and raw BIN deletion; daily cleanup remains explicit opt-in and manual cleanup requires preview/confirmation.
- Runtime wires RawCaptureRetentionManager into ArchiveMaintenanceService; a wiring regression was caught (wrong constructor keyword) and fixed before final verification.
- GitHub Actions run `49096668463`, commit `4f815ca20bd165410b6bb0bb88eaecb3a09a1aa4`: **169 tests passed**, workflow success.
- Remaining: raw capture max-size cap, raw capture backup retention, Analysis dashboard, advanced Flights/Aircraft filters and detail panels, structured log viewer, Windows manual GUI/restore validation and EXE packaging.


## Local Analysis dashboard and Windows build pipeline — 2026-12-13

- Added `services/analysis.py`: local-only archive snapshot with counts for Flights/Aircraft/TrackPoints, active/completed statuses, ICAO24/registration/type/route coverage, average altitude/speed, track source distribution, top origins/destinations/routes. No extra FR24 requests.
- Replaced Analysis placeholder with a background-thread dashboard; metrics and breakdowns are rendered from local repositories, so large archives do not block the Qt UI thread.
- Added unit tests for empty archive and aggregate calculations.
- Added bounded `--smoke-test-seconds 1..60` GUI launch mode and `--settings` CLI option; normal desktop launch remains unchanged.
- Added Windows GitHub Actions workflow `.github/workflows/windows-gui.yml`: installs PySide6/HTTP2 dependencies, runs all tests, builds one-file PyInstaller EXE, launches a short GUI smoke test and uploads a 7-day artifact. This is CI artifact only, not a GitHub Release.
- GitHub Actions unit-test run `49097213902`, commit `bad7fe41376838ce500b302c5dd64582ebd58d24`: **177 tests passed**.
- Windows GUI build/smoke run `49097213900` was still in progress at this checkpoint; do not mark Windows packaging verified until build, smoke-test and artifact-upload steps all succeed.


## Flights/Aircraft search and sorting — 2026-12-13

- Flights tab now has live text search across FR24 ID, callsign, flight number, ICAO24, registration, aircraft type, origin and destination; Radar table remains unfiltered.
- Aircraft tab has live search across ICAO24, registration, type and linked FR24 IDs.
- Flights and Aircraft tables support column sorting; selection remains linked by stable FR24 ID/ICAO24 values in item data.
- GitHub Actions run `49097466975`, commit `932cc05647df6906bc4ac437cf047bf3bd569920`: **177 tests passed**.
- Windows build workflow for this revision is still in progress; no claim of packaged EXE success until smoke test completes.


## Independent raw capture size policy — 2026-12-13

- Raw capture retention now has independent days/unlimited and maximum-size (GB) controls; default cap is 5 GB.
- When size limit is exceeded, oldest hash-verified processed BIN captures are pruned first. Pending, failed, unknown, unsafe, symlink and hash-mismatched captures remain protected.
- Runtime factory and GUI live policy update both pass max_size_bytes to RawCaptureRetentionManager.
- Added settings validation and runtime factory tests for the raw capture size cap.
- GitHub Actions run `49097804922`, commit `9bde437c208b808cccf319a60074c2615e84ae78`: **178 tests passed**, workflow success.
- Windows packaging workflow for this commit is still in progress.


## Full handoff and verified Windows EXE — 2026-12-13

- Created [HANDOFF_2026-12-13.md](HANDOFF_2026-12-13.md), a full recovery document covering project boundaries, approved architecture, FR24 protocol research, implementation modules, archive/retention, GUI, test inventory, exact commits/runs, artifact expiry and next steps.
- Corrected earlier stale status: Windows workflow run `49097804918` is **completed/success**, not still running.
- Windows job log confirms `Ran 178 tests`, PyInstaller `Build complete`, GUI smoke launch `--smoke-test-seconds 6` and successful artifact upload.
- Artifact: `FR24Collector-Windows-x64`, ID `16669527091`, ZIP size `263,329,786` bytes, ZIP SHA-256 `15ca712049e7e8d9b13b9f7f47259f63a6ce925669944fb0804ca0156d69aed2`, expires `2026-12-20 10:25:11 UTC`.
- Verified code commit used by the Windows build: `9bde437c208b808cccf319a60074c2615e84ae78`; separate unit run `49097804922`: 178 tests passed.
- The artifact is a temporary CI artifact, not a signed installer or official Release. No user-machine clean Windows 10/11 validation has yet been performed.
- Updated README, implementation plan, GUI spec, archive spec and project spec to remove stale "build pending" / "analysis placeholder" statements.
- Current main remains unchanged at `495255c166e1046ed1bcc0ed8a5315ea07519c79`.
