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
- `fr24_collector/core/lifecycle.py`: ограниченные переходы Flight lifecycle; COMPLETED требует явного подтверждения.
- `fr24_collector/config/settings.py`: versioned JSON settings, validation, secret-key rejection, atomic save.
- `config/settings.example.json`: безопасный пример настроек без секретов.
- `fr24_collector/archive/json_store.py`: atomic JSON write, previous version backup, append/read JSONL with strict integrity checks.
- `tests/test_domain_models.py`, `tests/test_settings.py`, `tests/test_archive_store.py`: стандартные unittest tests.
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
- Тесты локально не запускались в этой сессии. Не заявлять об их успешном прохождении до результата CI или фактического запуска.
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
