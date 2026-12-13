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
- `fr24_collector/core/lifecycle.py`: ограниченные переходы Flight lifecycle; COMPLETED требует явного подтверждения и фиксирует completed_at.\n- `fr24_collector/core/merge.py`: provenance-aware merge; источник-приоритет передаётся явно на уровне поля, конфликты сохраняются.
- `fr24_collector/config/settings.py`: versioned JSON settings, validation, secret-key rejection, atomic save.
- `config/settings.example.json`: безопасный пример настроек без секретов.
- `fr24_collector/archive/json_store.py`: atomic JSON write, previous version backup, append/read JSONL with strict integrity checks.\n- `fr24_collector/archive/serialization.py`: schema v1 serialization/deserialization for Aircraft, Flight, TrackPoint and FieldValue metadata.\n- `fr24_collector/archive/repositories.py`: file-backed Aircraft/Flight repositories and append-only TrackRepository with timestamp deduplication and separate conflict JSONL.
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
- GitHub Actions run #5 для commit `c5856f9d047ca60e2f1ad818dfb20d80daf260df` завершился успешно: job `unit-tests`, conclusion `success`.\n- CI для commit `a17d9af233bc0546319f88d23bf0d33b7b1e3e41` завершился успешно.\n- CI для commit `130ac766bff3cc5702655be313ef4e3df4ff0970` прошёл шаг `Run standard-library unit tests` успешно.\n- CI для commit `037a56ec9fd85bf1a85ab0305c547aee78381543` прошёл шаг `Run standard-library unit tests` успешно; все шаги job завершены успешно при последней проверке.\n- При добавлении transient gRPC retry fixture два промежуточных CI запуска выявили некорректно экранированный тестовый байт; fixture исправлена явным `bytes([0x80])`. Финальный CI для commit `e2422ec4eac36b899b5365164e45d56274728d73` прошёл unit-test step успешно.\n- Run: https://github.com/alisatsyplyarova-art/FR24-Live-Radar/actions/runs/49088906752\n- CI подтверждает прохождение текущих standard-library unittest. Локальный запуск в Windows в этой сессии не выполнялся.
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
\n## Следующий этап\n\nСледующий этап: устойчивость архива (crash recovery/quarantine, ArchiveWriter/backpressure), затем полноценные LiveFeed/FlightDetails schedulers и интеграция transport с decoder.\n\n## Network foundation — ограничения\n\n- HTTP/2 transport реализован, но ещё не соединён с HAR template loader и FR24 request orchestration.\n- RateLimiter пока задаёт общий минимальный интервал, не token-bucket и не динамический budget.\n- Radar area scheduler выбирает due area; геометрическое объединение/разделение зон пока не реализовано.\n- Enrichment queue и её persistence пока не реализованы.\n- HTTP response status и gRPC trailer должны проверяться вызывающим orchestration layer; transport сам не объявляет RPC успешным.\n\n## Текущие ограничения сетевой интеграции\n\n- LiveFeedExecutor принимает уже сформированные URL/body/headers; безопасная загрузка HAR template и построение body для конкретной RadarArea ещё не реализованы.\n- gRPC-Web compressed data frames явно отклоняются, пока декомпрессия не исследована и не протестирована.\n- Decoder bridge возвращает legacy Feed/FeedResponse; не связывает их с доменными Aircraft/Flight, поскольку соответствие внутреннего Feed ID с ICAO24/FR24 ID нельзя предполагать.\n- EnrichmentQueue пока in-memory; persistent queue, leases и восстановление после restart ещё впереди.\n\n## Latest branch checkpoint\n\n- Branch HEAD: `9e58822362d19e57e4b101fe8aa98ab47f702334`.\n- `main` HEAD по последней проверке остался `495255c166e1046ed1bcc0ed8a5315ea07519c79`.\n- В дереве ветки 76 entries; новая папка `fr24_collector/`, тесты и документация находятся отдельно от legacy root modules.\n- Тесты GitHub Actions прошли на последнем проверенном commit.\n