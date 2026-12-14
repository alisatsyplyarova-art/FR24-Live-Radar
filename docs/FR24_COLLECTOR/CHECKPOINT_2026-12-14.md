# FR24 Collector — checkpoint 2026-12-14

## Текущее состояние

- Репозиторий: `alisatsyplyarova-art/FR24-Live-Radar`.
- Рабочая ветка: `feature/fr24-collector-architecture`.
- Кодовый commit: `25039600726501a8c2cec3bfa0d7bc3abb4c7ef8`.
- Версия приложения: `0.1.5`.
- `main`, ESP32 firmware, `FR24-DimaD16-Test` и `C:\FR24_Standard_API` не изменялись.
- Все постоянные данные остаются в обычных файлах; SQL/SQLite не добавлялись.

## Последние изменения GUI и карты

- Каталог аэродромов сортируется по городу, названию и стране.
- Поле аэропорта поддерживает поиск/автоподсказки; выбор маркера карты подставляет аэропорт в поле.
- Самолёты отображаются SVG-иконками с поворотом по курсу.
- Карточки рейсов рядом с маркерами настраиваются чекбоксами.
- Изменения GUI, каталога и карточек включены в кодовую версию 0.1.5.

## Диагностика и безопасность журналов

Добавлено в текущем кодовом цикле:

- `fr24_collector/core/diagnostics.py`: UTF-8 rotating log `logs/fr24-collector.log`, ограничение размера 5 MiB и 5 архивных файлов по умолчанию.
- `redact_sensitive_text()` маскирует типовые значения Cookie, Set-Cookie, Authorization, Bearer, API keys, tokens, passwords, secrets и секретные query-параметры URL.
- `RedactingFormatter` применяет маскирование к итоговой записи, включая traceback.
- GUI настраивает журнал при запуске; ошибка создания runtime записывается через logger.
- ApplicationCore записывает исключения рабочих потоков; сообщения WorkerError также проходят маскирование.
- Добавлены 5 тестов в `tests/test_diagnostics.py`.

Это базовый механизм, а не завершённый security audit: требуется пройти все места, где ошибки/диагностика сохраняются в JSON enrichment queue, capture registry и GUI, и проверить маскирование на реальных типах исключений без публикации HAR или секретов.

## Проверки

- Unit workflow: run [49297079987](https://github.com/alisatsyplyarova-art/FR24-Live-Radar/actions/runs/49297079987), commit `25039600726501a8c2cec3bfa0d7bc3abb4c7ef8`: **189 tests passed**, workflow success.
- Windows workflow: run [49297080137](https://github.com/alisatsyplyarova-art/FR24-Live-Radar/actions/runs/49297080137), тот же commit. Повторный Windows run выполняется; предыдущий run [49296789446](https://github.com/alisatsyplyarova-art/FR24-Live-Radar/actions/runs/49296789446) выявил открытый RotatingFileHandler в тесте на Windows. Тест исправлен: обработчик закрывается в finally. До успешных build, smoke-test и artifact upload EXE для текущего commit не подтверждён.
- Предыдущий подтверждённый Windows artifact версии 0.1.5: artifact ID `16751709265`, имя `FR24Collector-v0.1.5-Windows-x64`, срок хранения до 2026-12-21 13:02:54 UTC. Он собран из commit `02af70b12e653ab4e3476e455b4f357e6d14505b`, то есть до добавления diagnostics logging.

## Следующие задачи

1. Завершить Windows build/smoke-test текущего commit и зафиксировать artifact/checksum.
2. Продолжить полный аудит redaction: persistent queue, capture registry, GUI error surfaces, backup manifests and logs; не записывать секреты из HAR.
3. Добавить диагностическую вкладку: состояние LiveFeed/FlightDetails/maintenance workers, последние циклы, ошибки, счётчики запросов и архива.
4. Реализовать просмотр журналов с фильтром уровня/периода и безопасным отображением.
5. Продолжить Flight/Aircraft detail panels, provenance/conflict history, numeric-aware table sorting and configurable columns.
6. Добавить backup retention/pruning и recovery/crash tests.
7. Провести ручную проверку на чистой Windows 10/11 машине; CI smoke-test не заменяет её.

## Ограничения

- Не делать merge/PR и не менять `main` без отдельного решения.
- Не менять ESP32 firmware и другие FR24 проекты.
- Не публиковать HAR, cookies, Authorization, tokens, raw captures или реальные настройки.
- Не заявлять полный secret audit завершённым до проверки всех путей хранения и отображения.
