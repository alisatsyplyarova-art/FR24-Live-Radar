# FR24 Collector — форматы данных, архив и восстановление

**УТВЕРЖДЕНО:** никакой SQL/SQLite/СУБД. Источник истины — обычные файлы проекта.

## 1. Предлагаемая структура каталогов

```text
FR24_Collector/
├── main.py
├── app/
├── gui/
├── core/
├── network/
├── decoder/
├── map/
├── history/
├── analysis/
├── config/
│   └── settings.json
├── captures/
│   └── live_*.bin
├── archive/
│   ├── aircraft/
│   │   └── ICAO24.json
│   ├── flights/
│   │   └── FR24_ID.json
│   ├── tracks/
│   │   └── FR24_ID.jsonl
│   ├── manifest.json
│   └── indexes/
├── exports/
│   ├── csv/
│   ├── json/
│   └── geojson/
├── logs/
│   ├── collector.log
│   ├── network.log
│   ├── decoder.log
│   ├── enrichment.log
│   ├── archive.log
│   └── application.log
├── backups/
└── tests/
```

## 2. Форматы

- settings: JSON;
- Aircraft: один JSON на ICAO24;
- Flight: один JSON на FR24 ID;
- Track: JSONL, одна точка на строку;
- raw capture: неизменяемый BIN;
- logs: текстовые LOG;
- exports: CSV/JSON/GeoJSON;
- manifest/indexes: JSON.

Все даты — UTC ISO 8601. ICAO24 — uppercase hex string длиной 6. FR24 ID — string, не integer. Координаты и физические параметры — числовые значения с валидацией. Отсутствующее значение — null/отсутствующее поле, никогда не синтетическое значение.

## 3. Field provenance

Каждое поле с источником должно сохранять:
- value;
- source/acquisition_source;
- confidence;
- observed_at;
- updated_at;
- raw_value/raw reference при доступности.

Не путать acquisition source (LiveFeed/ExtraFlightInfo/FlightDetails) с FR24 DataSource enum (ADSB/MLAT/FLARM/ESTIMATED/SATELLITE и др.).

## 4. JSON atomic write

1. Сформировать новый документ.
2. Записать временный файл рядом с целевым.
3. Flush/close; по возможности fsync.
4. Проверить JSON parse и обязательные поля.
5. Сохранить предыдущую валидную версию/backup согласно политике.
6. Атомарно заменить целевой файл (os.replace на одной файловой системе).
7. Обновить manifest и журнал.

Сбой до replace не должен уничтожить старую карточку. Восстановление использует валидный temp/backup; никогда не заменять повреждённый документ пустым объектом.

## 5. JSONL append и recovery

- Добавлять одну полностью сериализованную JSON запись с завершающим newline.
- Дедупликация по FR24 ID + timestamp.
- Старые точки разрешено добавлять в историю, но они не заменяют latest position.
- Одинаковый timestamp с разными координатами — conflict.
- При recovery неполную последнюю строку можно отделить/отбросить после сохранения исходного файла и записи в log.
- Повреждение в середине файла: оригинал помещается в quarantine, valid earlier lines сохраняются в восстановленной копии; не удалять оригинал.
- Recovery всегда создаёт запись диагностики.

## 6. Raw captures

Raw BIN неизменяемы. Сохранять до декодирования, если опция capture включена. Повторная обработка не должна создавать дубликаты точек; нужен журнал/manifest processed state. Не хранить HAR, cookies, auth headers или secrets как captures.

## 7. Manifest

Предлагаемый manifest содержит:
- schema_version;
- relative_path;
- entity_type;
- entity_id;
- size_bytes;
- modified_at;
- sha256;
- file_schema_version;
- integrity_status;
- last_verified_at.

Manifest — восстанавливаемый индекс, не источник истины. Если отсутствует или повреждён, сканировать файлы и пересоздать. Нельзя удалять данные только потому, что путь отсутствует в manifest.

## 8. Индексы поиска

Предлагаемые JSON индексы:
- by_icao24;
- by_fr24_id;
- by_registration;
- by_callsign;
- by_airport;
- by_timestamp (если потребуется).

Индексы — только ускорители. Источник истины — Aircraft/Flight JSON и Track JSONL. Любой индекс можно перестроить. Не создавать один JSON index без ограничения размера: при росте архива возможны shard/partition по префиксу/периоду. Стратегию выбрать после измерения объёма.

## 9. ArchiveWriter и concurrency

Все записи проходят через ArchiveWriter/очередь. Для одного Flight операции сериализуются. Временные файлы создаются рядом с оригиналом. GUI не ждёт дисковых операций.

Backpressure: ограничить очередь, отображать её размер и скорость обработки; при критическом backlog предупреждать пользователя. Нельзя молча терять точки.

## 10. Retention

Настраивается из GUI:
- tracks: days или unlimited;
- max archive size;
- raw captures: отдельная глубина days/unlimited; удаляются только processed BIN с совпадающим SHA-256, pending/failed/unknown сохраняются;
- backups retention отдельно;
- optional export retention отдельно.

Очистка:
- расписание, не на каждом radar refresh; daily automatic cleanup is opt-in and defaults disabled;
- manual preview/confirm/apply is available from GUI;
- предварительный расчёт освобождаемого размера;
- preview списка файлов;
- подтверждение пользователя;
- protected flights исключаются;
- активные Flight не удаляются;
- очистка tracks не удаляет Aircraft/Flight JSON;
- очистка raw BIN не затрагивает обработанные треки;
- журналировать все удалённые файлы и причину.

Текущий max_size_gb ограничивает суммарный размер Track JSONL, а не весь archive root. Raw captures имеют отдельную age/unlimited policy без отдельного max-size cap. Backup retention/pruning пока не реализован.

## 11. Backup

Реализованные категории:
- settings;
- archive;
- captures (optional);
- logs (optional).

HAR, cookies, tokens, Authorization, `.env` и явные secret files исключаются. Backup создаётся во временном каталоге, каждый файл проверяется по size/SHA-256, затем manifest помечается complete и каталог атомарно переименовывается.

Безопасный процесс:
1. Создать временный каталог backup.
2. Зафиксировать согласованный snapshot файлов.
3. Скопировать выбранные категории.
4. Проверить размеры и hashes.
5. Создать backup manifest.
6. Выполнить read/parse verification.
7. Пометить копию complete.
8. Только после успеха применять retention к старым backup.

Restore:
- выбрать и проверить backup;
- подтвердить действие;
- сделать safety backup текущего состояния;
- атомарно восстановить файлы из manifest;
- extra current files not present in snapshot are preserved (merge restore, no implicit delete);
- записать результат.

Не удалять предыдущую хорошую копию при неудаче нового backup. Backup retention/pruning пока не реализован.

## 12. Schema migration

Каждый JSON имеет schema_version. Миграции выполняются контролируемо:
- сначала backup;
- проверить входную схему;
- преобразовать во временный файл;
- проверить выход;
- атомарно заменить;
- сохранить журнал migration.
Нельзя молча трактовать неизвестную будущую версию схемы как текущую.

## 13. Открытые вопросы

- окончательная схема field_metadata;
- manifest sharding/обновление;
- индексный формат и rebuild strategy;
- consistency snapshot для backup при параллельной записи реализован через ArchiveWriter queue barrier и TrackRepository maintenance lock; сторонние writers вне этих механизмов не покрыты;
- точная политика quarantine;
- raw capture max-size cap;
- backup retention limits и расписание.


## 14. Фактическая реализация raw captures (2026-12-13)

- Raw response body сохраняется неизменным в `captures/*.bin` до protobuf decode.
- `captures/capture_registry.json` хранит SHA-256, размер, UTC capture time, request index, status, decoder version, error и deleted_at.
- Статусы: pending, processed, failed, deleting, deleted.
- Отдельная raw capture retention policy: days/unlimited; только processed и SHA-256 verified captures могут быть удалены. Pending/failed/unknown/missing/hash-mismatch/symlink files сохраняются.
- Перед unlink статус становится deleting; после unlink registry фиксирует deleted, что позволяет повторить незавершённое удаление при следующем запуске.
- CI run `49096668463`: 169 tests passed.
