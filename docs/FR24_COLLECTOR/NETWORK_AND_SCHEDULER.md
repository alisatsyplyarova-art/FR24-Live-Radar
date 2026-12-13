# FR24 Collector — Network Engine и планировщики

Статус: проектирование. Конкретные лимиты FR24 должны быть подтверждены измерениями и условиями сервиса; значения из примеров не считать разрешёнными лимитами.

## 1. Цели

- Стабильный LiveFeed polling.
- Независимое фоновое FlightDetails enrichment.
- Общий транспорт и единая политика rate limiting.
- LiveFeed имеет более высокий приоритет.
- Временный разрыв сети не останавливает приложение и не очищает последние данные.
- Никаких бесконечных повторов при блокировке или запрете доступа.

## 2. Компоненты

- HttpTransport: HTTP/2, заголовки, timeout, отправка запросов.
- RateLimiter: общий бюджет запросов и приоритеты.
- RetryManager: retry/backoff/jitter/Retry-After.
- LiveFeedScheduler: планирование зон.
- EnrichmentScheduler: FlightDetails queue.
- ConnectionMonitor: состояние соединения, last success/error, latency.
- RequestRecorder: безопасная диагностическая запись; секреты исключены.

LiveFeed и FlightDetails могут использовать общий HTTP/2 transport/session, но имеют разные очереди, политики TTL и обработку результата.

## 3. LiveFeed scheduler

Цикл:
1. Получить включённые radar areas.
2. Проверить координаты/радиусы.
3. Объединить пересекающиеся области только если это сохраняет полное покрытие и не нарушает лимиты FR24.
4. Разделить слишком большую объединённую область.
5. Удалить дублирующиеся/эквивалентные запросы.
6. Приоритизировать активную область пользователя и давно не обновлявшиеся зоны.
7. Выполнить запросы с общим rate limiter.
8. Сохранить raw response, если включено.
9. Декодировать и передать в DomainEngine.
10. Записать статистику и перейти к следующему циклу.

Для справедливости использовать round-robin/aging: низкоприоритетная зона не должна голодать бесконечно. Изменение приоритета не должно приводить к нарушению общего rate limit.

## 4. Area model

Предлагаемые поля:
- area_id;
- name;
- enabled;
- center_latitude;
- center_longitude;
- radius_km;
- interval_seconds;
- priority;
- last_requested_at;
- last_success_at;
- last_error;
- next_due_at.

Правила объединения/разбиения зон требуют unit tests с геометрией и границами допустимых запросов. Нельзя предполагать, что простой bounding circle всегда эквивалентен исходным кругам.

## 5. FlightDetails enrichment

Очередь независима от LiveFeed. Предлагаемые поля задания:
- fr24_id;
- reason / requested_fields;
- priority;
- created_at;
- next_attempt_at;
- attempt_count;
- last_result;
- last_error;
- lease/worker state.

Правила:
- не создавать дубликаты одного активного задания;
- активные Flight обычно выше по приоритету;
- не запрашивать снова до соответствующего TTL;
- ограничить concurrency;
- при занятом общем rate budget откладывать enrichment;
- при 401/403 приостановить enrichment и показать ошибку;
- после перезапуска восстанавливать очередь из файлового состояния/переоценивать кандидатов по TTL.

TTL-кандидаты из исследовательского прототипа (успех 6h, NOT_FOUND 5m, прочая ошибка 60s) — наблюдавшиеся настройки старого проекта, не утверждённые значения новой архитектуры.

## 6. Retry policy

| Ситуация | Реакция |
|---|---|
| HTTP 200 + gRPC status 0 + валидный payload | Успех |
| HTTP 200 + gRPC error | Ошибка RPC, не успех |
| HTTP 401 | Приостановить запросы, уведомить пользователя |
| HTTP 403 | Приостановить запросы, уведомить пользователя |
| HTTP 429 | Соблюдать Retry-After, иначе увеличивать задержку |
| HTTP 5xx | Ограниченный exponential backoff + jitter |
| Timeout / connection / DNS | Ограниченный повтор с backoff |
| Пустое тело | Ошибка/диагностика; last_seen не обновлять |
| Ошибка protobuf | Сохранить raw BIN при включённом capture, логировать, не портить существующие модели |

Все повторные попытки ограничены. Не делать бесконечные retry. Для 401/403 автоматический retry до бесконечности запрещён. Политика возобновления после исправления авторизации/доступа должна быть явной.

## 7. Backoff

Предлагаемая формула: delay = min(cap, base * 2^attempt) + random_jitter. Если есть валидный Retry-After, он имеет приоритет, но должен быть ограничен защитной политикой приложения. Точные base/cap/jitter — OPEN и должны определяться по наблюдениям, не угадываться.

RateLimiter должен учитывать оба вида запросов. Приоритет LiveFeed не означает обход ограничений FR24.

## 8. Connection state

- STOPPED;
- CONNECTING;
- ONLINE;
- RECONNECTING;
- ERROR.

Показывать:
- last_success_at;
- last_error_at;
- consecutive_failures;
- current_backoff;
- last response latency;
- last data age;
- pending queue counts.

Во время отключения последний известный радар остаётся видимым. Ошибка FlightDetails не должна автоматически переводить успешный LiveFeed в ERROR; статусы каналов и общий статус приложения различаются.

## 9. HTTP/gRPC transport

Исследованный upstream prototype использовал httpx.Client(http2=True), rate limiter, retries для сетевых ошибок, 429 и 5xx; 401/403 останавливались. HAR применялся как шаблон protobuf request и allowlist заголовков, cookies/Authorization не должны попадать в репозиторий.

HTTP 200 недостаточен для подтверждения RPC успеха. Проверять gRPC-Web trailer и grpc-status. Компрессированные frames должны поддерживаться только после отдельного тестирования; не предполагать, что любой ответ uncompressed.

## 10. Request diagnostics

network log fields:
- timestamp_utc;
- request_type;
- request_id;
- area_id;
- http_status;
- grpc_status;
- duration_ms;
- response_size;
- retry_count;
- error_category;
- next_retry_at.

Не логировать cookies, authorization, токены, секретные request headers, полный HAR или приватную runtime-конфигурацию.

## 11. Нагрузочная устойчивость

- Ограниченные очереди и backpressure.
- Не блокировать GUI.
- Archive backlog мониторится.
- Декодирование не должно держать network worker дольше необходимого.
- Ошибка одной зоны не должна отменять остальные.
- Ошибка FlightDetails не блокирует LiveFeed.
- Сохранение raw response выполняется до декодирования, если capture включён.

## 12. Проверки

- 429 с Retry-After и без него;
- 401/403 и ручное восстановление;
- 5xx;
- timeout/DNS/connection reset;
- HTTP 200 + grpc-status != 0;
- повреждённый/пустой protobuf;
- повторный ответ и дублирующиеся точки;
- несколько зон, overlap и split;
- starvation приоритетных зон;
- LiveFeed при занятой enrichment queue;
- рестарт с незавершёнными заданиями.

## Implemented service wiring (2026-12-13)

`LiveFeedCollectorService.run_once()` now connects `LiveFeedScheduler` → protobuf-aware HAR request builder → `LiveFeedExecutor` → gRPC-Web/Protobuf decoder → domain adapter/upsert → `ArchiveWriter` → `EventBus`. Ordinary and selected feed variants are merged by FR24 ID; track samples are unioned without discarding unique points. Network failures and archive failures are reported separately. The service is single-cycle only; the continuous application loop and GUI lifecycle remain pending.

FlightDetails has its own `FlightDetailsExecutor` and typed response decoder. It shares the RateLimiter and RetryManager policy but remains separately scheduled through the persistent EnrichmentQueue; its worker lifecycle is pending.

## FlightDetails queue worker foundation

`FlightDetailsEnrichmentService.run_once()` claims one persistent job, calls FlightDetailsExecutor, applies typed response data, writes Aircraft/Flight/TrackPoint and completes with success/not_found/error TTL. Transient exhausted HTTP/gRPC failures and archive failures are rescheduled in the JSON-backed queue. The outer continuous worker loop and ApplicationCore shutdown remain pending.

## Runtime implementation checkpoint (2026-12-13)

- `services/runtime.py` creates one shared HTTP/2 transport, RateLimiter and RetryManager for LiveFeed and FlightDetails; loads the local HAR using strict header allowlist; configures radar area scheduler and file-backed repositories.
- `LiveFeedCollectorService` now enqueues incomplete active Flight IDs into the persistent JSON EnrichmentQueue. Selected flights receive higher queue priority. Queue TTL/dedupe prevents repeated FlightDetails requests on every LiveFeed update.
- `FlightDetailsEnrichmentService` runs as a separate ApplicationCore worker and uses independent request execution/TTL, while sharing the global rate limiter.
- `ApplicationCore` starts/stops both workers, waits for in-flight operations and closes ArchiveWriter/transport only after workers stop.
- GUI startup creates runtime automatically when HAR path and at least one enabled/valid area are configured; otherwise it opens in configuration mode.

## Online map provider checkpoint

- OpenStreetMap Standard is the provisional default, not a permanent provider lock-in. Settings support a custom HTTPS `{z}/{x}/{y}` tile URL and attribution.
- The implementation uses Leaflet attribution, a stable application User-Agent and browser HTTP cache. It does not prefetch tiles or implement offline bulk download. See the official policy: https://operations.osmfoundation.org/policies/tiles/.
