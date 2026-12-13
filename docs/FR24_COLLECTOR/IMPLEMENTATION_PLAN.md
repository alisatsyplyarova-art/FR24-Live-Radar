# FR24 Collector — план реализации и журнал решений

Статус: план. Никакой этап не считается выполненным без фактического кода и проверок.

## 1. Правила перехода к реализации

Перед кодированием:
- проверить текущую ветку и рабочее дерево;
- изучить релевантный старый код, не копировать его вслепую;
- сохранить все секреты вне Git;
- сверить документы и открытые решения;
- добавлять тесты вместе с модулем;
- делать небольшие тематические commits;
- не менять main напрямую.

Работать в ветке `feature/fr24-collector-architecture`. PR/merge не создавать до отдельного решения пользователя.

## 2. Этапы

### Phase 0 — документация и фиксация архитектуры
- [x] Создать отдельную GitHub branch от main.
- [x] Добавить документационный индекс и спецификации.
- [x] Проверить исходную структуру репозитория и начать сверку legacy-кода.
- [ ] Провести полную сверку документов с локальным audit/spec и исследовательским репозиторием.
- [ ] Закрыть критические OPEN решения (карта provider, API limits, final runtime settings).

### Phase 1 — базовая структура и конфигурация
- [x] Пакетная структура.
- [x] Settings schema + validation (migration framework ещё требуется).
- [x] Domain models, identity rules, lifecycle guards, provenance merge.
- [x] EventBus foundation.
- [x] ApplicationCore worker lifecycle, error backoff, graceful stop and closeable resource shutdown.
- [ ] Structured logging и полный secret redaction audit.

### Phase 2 — доменные модели
- [x] Aircraft, Flight, TrackPoint, FieldValue.
- [x] ICAO24/FR24 identity separation and validation.
- [x] Provenance-aware field merge and conflict records.
- [x] Lifecycle transitions and unit tests.

### Phase 3 — Decoder integration
- [x] gRPC-Web frame/trailer parsing and status validation.
- [x] Bridge to existing LiveFeed protobuf decoder.
- [x] ordinary + selected feed extraction.
- [x] ExtraFlightInfo typed parser and ICAO24 validation.
- [x] LiveFeed → Aircraft/Flight/TrackPoint domain adapter with provenance and identity linking.
- [x] FlightDetails typed request/response decoder, including full details/trail/position buffer.
- [x] Corrected TrackPoint source_frame provenance to use gRPC frame index.
- [x] Decode LiveFeed track/altitude/speed/on_ground fields with signed int32 semantics.
- [ ] Raw-to-decoded traceability and safe golden fixtures.

### Phase 4 — Network Engine
- [x] HTTP/2 transport foundation.
- [x] RateLimiter and bounded RetryManager.
- [x] Connection state model and radar area scheduler foundation.
- [x] LiveFeed executor with HTTP/gRPC retry gate.
- [x] HAR template loader and validated area request-body builder.
- [x] In-memory EnrichmentQueue with TTL/priority/concurrency.
- [x] Wire HAR, area scheduler, transport, decoder, archive and event bus into LiveFeed service/runtime factory.
- [x] Persistent JSON enrichment queue with pending/running recovery, retry schedule and TTL persistence.
- [x] Continuous LiveFeed/FlightDetails worker loop, bounded polling/backoff and graceful shutdown via ApplicationCore.
- [ ] Distributed/multi-process coordination (not required for single-process desktop app).
- [x] Service tests for LiveFeed cycle, ordinary/selected merge, archive writes and failure paths.
- [x] Runtime integration test from settings/HAR through mocked transport.

### Phase 5 — Archive
- [x] Atomic JSON repository and JSONL helpers.
- [x] Aircraft/Flight/Track file repositories and duplicate/conflict handling.
- [x] Rebuildable manifest and search indexes.
- [x] Torn-tail recovery with original preservation and SHA-256 verification.
- [x] Middle-corruption detection; complete corrupt lines are never silently truncated.
- [ ] Dedicated quarantine/review workflow for middle-corruption files.
- [x] ArchiveWriter bounded queue/backpressure and worker lifecycle foundation.
- [x] Track JSONL torn-tail recovery with verified original copy.
- [x] File-based backup manifest, SHA-256 verification, safety backup before restore and atomic file restore; extra current files are preserved.
- [ ] Backup retention/pruning policy and full-project consistency checks under all external writers.
- [x] Track retention preview and configurable cleanup (days/unlimited + size cap; active/protected flights preserved).
- [x] Backup-first atomic JSONL rewrite to quarantine/retention backup area.
- [x] Daily maintenance worker; scheduled deletion is explicit opt-in and defaults off; manual preview/confirm/apply available in GUI.
- [x] Separate raw capture retention policy (days/unlimited + independent maximum-size GB); only verified processed BIN files are eligible.
- [ ] Backup retention/pruning policy.
- [ ] Crash/recovery tests.

### Phase 6 — GUI shell and Radar
- [x] PySide6 app shell/navigation (Radar, Flights, Aircraft, History, Analysis, Settings tabs).
- [x] GUI event bridge and ApplicationCore start/stop controls.
- [x] Online Leaflet map in Qt WebEngine with HTTPS tiles, attribution and local tile cache foundation.
- [x] Aircraft/flight marker updates, selection bridge and track overlay foundation.
- [x] Review OSM tile usage policy, attribution, cache and no-prefetch restrictions.
- [x] OpenStreetMap Standard provisional default + custom HTTPS tile provider setting.
- [ ] Final provider choice after deployment scale/terms are confirmed.
- [x] Windows CI one-file EXE build + 6-second GUI smoke-test + artifact upload.
- [ ] Windows 10/11 user clean-machine/manual GUI checks and full interactive workflow tests.

### Phase 7 — Flights and Aircraft
- [x] Basic Flights and Aircraft tables with live event updates and selection.
- [x] Search Flights by FR24 ID, callsign, flight number, ICAO24, registration, type and route.
- [x] Search Aircraft by ICAO24, registration, type and linked FR24 IDs.
- [x] Column sorting foundation.
- [ ] Virtualized/model-view table as needed; numeric-aware sorting and configurable columns.
- [ ] Flight detail/provenance and prior-value conflict history.
- [ ] Aircraft detail/images/linked flights.
- [ ] Identity conflict UI.

### Phase 8 — History and Analysis
- [x] Select Flight by FR24 ID/callsign/flight number and filter track by UTC date/time range.
- [x] TrackPoint table with timestamp, position, altitude, speed, track, vertical speed and source.
- [x] Playback at 1x/2x/5x/10x/30x; map follows historical coordinates.
- [x] CSV, JSON and GeoJSON exports.
- [ ] Filter by track source (LiveFeed/PositionBuffer/FlightDetails trail) and more advanced history search.
- [x] Initial local-only Analysis dashboard: archive counts, lifecycle, data coverage, track source distribution, top airports/routes and average altitude/speed.
- [ ] Charts, date filters, trends and advanced analysis dashboards.

### Phase 9 — Settings and diagnostics
- [x] FR24 HAR path selection and radar-area configuration UI with JSON persistence.
- [x] Map provider/tile URL/attribution/cache/max zoom settings.
- [x] Track archive retention days/unlimited/max size controls.
- [x] Separate raw capture retention days/unlimited/max-size controls (default 5 GB).
- [x] Manual combined preview and confirmation before Track JSONL/raw BIN cleanup.
- [x] Explicit opt-in setting for daily scheduled cleanup (default disabled).
- [x] Backup create/verify/restore controls in GUI (captures/logs are optional backup categories).
- [ ] Remaining settings pages (network, enrichment, GUI, logs).
- [ ] Network/collector diagnostics view.
- [x] GUI backup create/verify/restore controls; restore requires stopped collector and app restart.
- [ ] Log viewer.

### Phase 10 — Integration, packaging, release
- [x] Windows GitHub Actions workflow: dependencies, 178 unit tests, one-file PyInstaller EXE, GUI smoke launch, artifact upload — all successful in run `49097804918`.
- [ ] Windows 10/11 clean-machine verification on user's environment.
- [ ] EXE build size/startup/security review and install/run documentation.
- [ ] Release notes/checksums;
- no publication until user approves.

## 3. Definition of Done

A module is complete only when:
- contract documented;
- implementation exists;
- validation/error paths exist;
- unit tests pass;
- integration points are tested or explicitly stubbed;
- logs redact secrets;
- docs reflect actual behavior;
- status is not described as implemented before evidence exists.

## 4. Test strategy

- Unit tests: models, validation, merge, lifecycle, geometry, retry policy, serialization.
- Golden fixtures: known LiveFeed/FlightDetails samples with secrets removed.
- Protocol tests: gRPC-Web frames, trailers, grpc-status, malformed/empty payload.
- Integration tests: mocked transport and scheduler.
- Storage tests: atomic replace, interrupted write, JSONL torn tail, middle corruption, manifest rebuild, backup verification, restore.
- GUI tests: selection persistence, no GUI-thread blocking, marker updates, map state preservation.
- Recovery tests: process interruption/restart and duplicate capture processing.
- Security tests: secret redaction and repository secret scan.
- Performance tests: large Flight list, long JSONL tracks, bounded queues, tile cache.

## 5. Current verified status (2026-12-13)

- GitHub repository `alisatsyplyarova-art/FR24-Live-Radar` exists; default branch is `main`.
- New branch `feature/fr24-collector-architecture` was created from `main`.
- Architecture docs and development log are present in that branch.
- Initial domain models, identity rules, lifecycle guards, provenance-aware merge, JSON settings, serializers, file repositories, track deduplication and unit tests have been added.
- GitHub Actions unit tests have passed repeatedly, including domain/archive/network, gRPC, HAR and LiveFeed executor additions; latest verified test run `49097804922` for commit `9bde437c208b808cccf319a60074c2615e84ae78` succeeded (**178 tests**); Windows build/smoke/artifact run `49097804918` also succeeded.
- GitHub Actions unittest workflow is active; run `49090202996` for commit `496fc08da75014a40c4b0b28a0acd30ac456b66c` passed.
- Existing README describes an older lightweight radar and local collector; this new Collector architecture is a planned evolution/rebuild and does not imply that the old code already implements these designs.
- Source code has now been added in the new `fr24_collector/` package; legacy root modules remain unchanged.
- Tests were run by GitHub Actions, not locally in this session. No EXE build/install was run.
- No changes were made to main.

## 6. Decision log

| Date | Decision | Status |
|---|---|---|
| 2026-12-13 | New GUI; do not recover old GUI as implementation | APPROVED |
| 2026-12-13 | Online map for FR24 Collector | APPROVED |
| 2026-12-13 | Aircraft keyed by verified ICAO24; Flight keyed by FR24 ID | APPROVED |
| 2026-12-13 | No automatic merge on ICAO24 conflict | APPROVED |
| 2026-12-13 | File storage only; no SQL/SQLite/database | APPROVED |
| 2026-12-13 | Track archive depth configurable in GUI | APPROVED |
| 2026-12-13 | LiveFeed priority over FlightDetails enrichment | DESIGN DECISION |
| 2026-12-13 | PySide6 + Qt WebEngine + Leaflet | IMPLEMENTED FOUNDATION |
| 2026-12-13 | OpenStreetMap Standard as provisional default; custom HTTPS tile provider supported | PROVISIONAL; final deployment provider remains configurable |

## 7. Change log

### 2026-12-13
- Created branch `feature/fr24-collector-architecture` from `main`.
- Added project handoff index, architecture spec, network/scheduler spec, GUI spec, archive/data formats spec, implementation roadmap.
- Added source modules and tests in isolated `fr24_collector/` and `tests/` directories; legacy root modules remain unchanged.


## 8. Latest implementation progress

See [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) for exact files, commits, test status and known limitations.


## 9. GUI/runtime checkpoint — 2026-12-13

- Runtime factory and GUI startup wiring exist in `fr24_collector/services/runtime.py` and `fr24_collector/gui/`.
- Current branch includes the first runnable application shell and configuration screens, but no Windows manual validation or EXE packaging has been performed.
- The last CI failure was traced to an attribution serialization expectation in `test_map_html`; code fix commit `a05270d811bad011a2d3432ff1c7805cfc7e3ea3` uses `ensure_ascii=False`. Verify the new workflow run before marking the regression resolved.


## 10. Retention checkpoint — 2026-12-13

- Track-only retention is implemented with preview, active/protected-flight preservation, max-size pruning, corrupt-file skip, original backup and atomic replacement.
- Scheduled cleanup is disabled by default. User must explicitly enable daily automatic cleanup; manual cleanup always requires preview and confirmation.
- The max-size cap currently applies to Track JSONL total, not all archive subfolders. Raw captures and backup retention are separate future work.
- Verified CI: run `49095346686`, commit `cf52ff1f32ea7c0365b630703c78ec296b39193b`, 157 tests passed.


## 11. Latest verified test checkpoint

- GitHub Actions run `49095440901`, commit `ac1cdad945a34835e1aa95f866a044d8b663df9e`: **157 tests passed**.
- Retention policy is configurable in GUI; automatic daily cleanup is opt-in and defaults off. Manual preview/confirm/apply is available.


## 12. Backup verification checkpoint

- `BackupManager` supports settings/archive/captures/logs snapshots, explicit HAR/secret exclusion, complete manifest, per-file SHA-256 and size verification.
- Restore verifies the source, creates a safety backup of current files, atomically replaces listed files and preserves extra files not present in the snapshot.
- GUI exposes asynchronous create, verify-latest and restore workflows. Restore requires the collector to be stopped and closes/restarts the app after completion.
- GitHub Actions run `49095889503`, commit `78f77572748a1d146ee57c6f92919a2e2922925e`: 163 tests passed.


## 11. Backup/restore checkpoint — 2026-12-13

- File-based backup snapshots, per-file SHA-256 verification, secret/HAR/symlink exclusion, safety backup and non-destructive restore are implemented.
- GUI provides asynchronous create/verify/restore actions; restore requires the collector to be stopped and closes the app afterward so restored settings can be reloaded.
- Snapshot barrier coordinates ArchiveWriter queue and track maintenance lock.
- Verified CI: run `49095926273`, commit `fa4c0e58229fdfdadeb3596ec70c444cfd68d1d1`, 163 tests passed.
- Remaining: clean-machine Windows restore verification, backup retention policy, recovery simulation and packaging.


## 13. History and raw capture retention checkpoint — 2026-12-13

- History UI supports UTC range, flight selection, track table, map-follow playback (1x–30x) and CSV/JSON/GeoJSON.
- Raw LiveFeed bodies are preserved as immutable BIN captures with a SHA-256 registry and decode status.
- Separate raw capture retention days/unlimited policy is implemented; only processed, hash-verified captures can be deleted. Pending/failed/unknown/corrupt captures are preserved.
- Combined maintenance preview/apply covers track and raw capture cleanup; scheduled cleanup remains opt-in and defaults off.
- Verified CI: run `49096668463`, commit `4f815ca20bd165410b6bb0bb88eaecb3a09a1aa4`, 169 tests passed.
- Remaining: Analysis, advanced Flights/Aircraft filters and provenance detail, raw capture size cap, backup pruning, structured logs, Windows UI validation and packaging.


## 14. Analysis and Windows CI checkpoint — 2026-12-13

- Initial local-only Analysis service and GUI dashboard are implemented; no extra FR24 requests are made for metrics.
- Windows build workflow installs GUI dependencies, runs tests, packages one-file EXE, performs bounded GUI smoke launch and uploads artifact.
- Unit CI: run `49097213902`, commit `bad7fe41376838ce500b302c5dd64582ebd58d24`, 177 tests passed.
- Windows workflow run `49097213900` was still running at documentation time; packaging remains unverified until all steps complete.


## 15. Flights/Aircraft table checkpoint — 2026-12-13

- Basic live search and sortable table foundations are implemented for Flights and Aircraft; Radar remains an unfiltered live overview.
- Search fields preserve identifier semantics; stable FR24 ID/ICAO24 values remain attached to table rows.
- Verified CI: run `49097466975`, commit `932cc05647df6906bc4ac437cf047bf3bd569920`, 177 tests passed.


## 16. Raw capture size policy checkpoint — 2026-12-13

- Raw capture retention has its own days/unlimited and max-size controls; default maximum is 5 GB.
- Only processed captures with verified content hash are eligible for age/size pruning; pending/failed/unknown captures are protected.
- Verified CI: run `49097804922`, commit `9bde437c208b808cccf319a60074c2615e84ae78`, 178 tests passed.


## 17. Full handoff and Windows packaging checkpoint — 2026-12-13

- Full recovery document: [HANDOFF_2026-12-13.md](HANDOFF_2026-12-13.md).
- Verified code commit: `9bde437c208b808cccf319a60074c2615e84ae78`; unit run `49097804922`: 178 tests passed.
- Windows run `49097804918`: all steps succeeded, including one-file PyInstaller build, six-second GUI smoke test and artifact upload.
- Artifact `FR24Collector-Windows-x64`, ID `16669527091`, expires 2026-12-20 10:25:11 UTC.
- Remaining: clean Windows 10/11 user-machine validation; no official release or merge has been made.
