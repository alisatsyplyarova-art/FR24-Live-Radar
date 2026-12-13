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
- [x] Проверить исходную структуру репозитория и начать сверку legacy-кода.\n- [ ] Проверить документы на противоречия.
- [ ] Сверить проектную спецификацию с локальным audit/spec и исследовательским репозиторием.
- [ ] Закрыть критические OPEN решения.

### Phase 1 — базовая структура и конфигурация
- Пакетная структура.
- Settings schema + validation + migrations.
- ApplicationCore lifecycle.
- Logging и redaction.
- Unit tests.

### Phase 2 — доменные модели
- Aircraft, Flight, TrackPoint, FieldMetadata.
- Identity resolver и conflict model.
- Field merge/freshness rules.
- Lifecycle transitions.
- Unit/property tests.

### Phase 3 — Decoder integration
- Интеграция проверенного gRPC-Web/Protobuf decoder.
- LiveFeed ordinary + selected feeds.
- ExtraFlightInfo.
- FlightDetails typed decoder.
- Raw-to-decoded traceability.
- Golden fixtures без cookies/tokens.
- Regression tests.

### Phase 4 — Network Engine
- HTTP/2 transport.
- RateLimiter.
- RetryManager.
- ConnectionMonitor.
- LiveFeedScheduler and areas.
- EnrichmentScheduler.
- Integration tests with mocked HTTP/gRPC.

### Phase 5 — Archive
- Atomic JSON repository.
- JSONL TrackRepository.
- ArchiveWriter queue/backpressure.
- Manifest/indexes.
- recovery/quarantine.
- backup/restore.
- retention preview and cleanup.
- crash/recovery tests.

### Phase 6 — GUI shell and Radar
- PySide6 app shell/navigation.
- worker/event bridge.
- online map integration.
- tile provider review and selection.
- aircraft markers/layers.
- stable selection and map state.
- UI tests/manual checks.

### Phase 7 — Flights and Aircraft
- virtualized/model-view table as needed;
- filters/sort/columns;
- Flight detail/provenance;
- Aircraft detail/images/linked flights;
- identity conflict UI.

### Phase 8 — History and Analysis
- history search;
- track source separation;
- playback;
- exports;
- analysis dashboards using local archive only.

### Phase 9 — Settings and diagnostics
- all settings pages;
- network/collector diagnostics;
- archive/backup controls;
- log viewer.

### Phase 10 — Integration, packaging, release
- full regression;
- Windows 10/11 verification;
- EXE build and clean-machine test;
- install/run documentation;
- release notes/checksums;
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
- Architecture docs and development log are present in that branch.\n- Initial domain models, identity rules, lifecycle guards, provenance-aware merge, JSON settings, serializers, file repositories, track deduplication and unit tests have been added.\n- GitHub Actions unit tests have passed repeatedly, including domain/archive/network, gRPC, HAR and LiveFeed executor additions; latest verified test step for commit `9e588223` succeeded.\n- A GitHub Actions unittest workflow has been added; its result is not yet confirmed.
- Existing README describes an older lightweight radar and local collector; this new Collector architecture is a planned evolution/rebuild and does not imply that the old code already implements these designs.
- Source code has now been added in the new `fr24_collector/` package; legacy root modules remain unchanged.
- Tests have not been run locally in this session; CI result must be checked. No EXE build/install was run.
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
| 2026-12-13 | PySide6 + Qt WebEngine + Leaflet | PROPOSED, provider unresolved |

## 7. Change log

### 2026-12-13
- Created branch `feature/fr24-collector-architecture` from `main`.
- Added project handoff index, architecture spec, network/scheduler spec, GUI spec, archive/data formats spec, implementation roadmap.
- Documentation only; no runtime code changes.
\n\n## 8. Latest implementation progress\n\nSee [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) for exact files, commits, test status and known limitations.\n