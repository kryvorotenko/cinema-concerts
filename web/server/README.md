> **Довідка компонента.** Спільний C01 використовує тільки [кореневий запуск](../../README.md) та [контракт команди](../../docs/contracts/README.md). Окремі Compose-проєкти й окремі бази для лабораторних не використовуються.

## Web ЛР4

Платіжні маршрути описані в [OpenAPI ЛР4](../openapi.payments.yaml) і працюють у спільному Compose-проєкті. Тести створюють бронювання, тимчасово зупиняють publisher, активують контрольовані аварії й короткочасно вимикають симулятор.

Перевірки виконуються спільними командами з кореневого [README](../../README.md).

## Web ЛР5

Клієнт стрічки доступний за `http://localhost:8081/notifications.html` після запуску `python -m http.server 8081 --directory web/client` з кореня репозиторію. Він отримує одноразовий квиток за cookie сесії та після перепідключення дочитує сповіщення від останньої застосованої позиції. Обидва шлюзи перевіряють чинність сесій щосекунди й закривають її з’єднання з кодом `1008` після виходу.

Nginx передає `Upgrade` та `Connection` через HTTP/1.1 і має `proxy_read_timeout 60s`. Шлюзи в Compose надсилають WebSocket Ping кожні 10 с та чекають Pong до 10 с. Кожне з’єднання має чергу на 32 позиції. Шлюз завершує його з кодом `1013` після переповнення або якщо запис кадру триває понад 5 с.

Для WebSocket-перевірок потрібен пакет `websockets` (встановлюється через кореневий `requirements-checks.txt`); перевірки виконуються на спільному Compose-стеку.

# Web API та фонові процеси C01

Один образ запускає API, шлюзи, publisher і worker; процес задає кореневий `docker-compose.yml`. Актуальні команди запуску — у [кореневому README](../../README.md).

| Модуль | Що дає |
|---|---|
| `main.py` | процес API (`app-a`, `app-b`, `app-canary`) і предметні маршрути C01 |
| `gateway.py` | процес шлюзу: `/v1/ws`, читання `notifications` у групі `GROUP_ID` |
| `publisher.py`, `worker.py`, `router.py` | робочі фонові процеси |
| `config.py` | налаштування й режими дослідів зі змінних середовища |
| `db.py`, `cache.py`, `broker.py` | PostgreSQL, Redis, Kafka (`acks=all`, підтвердження після оброблення) |
| `middleware.py`, `jsonlog.py`, `metrics.py`, `telemetry.py` | `X-Request-ID`, журнал JSON, `/metrics`, траси OpenTelemetry |
| `problems.py` | помилки у форматі Problem Details |
| `service.py`, `lifecycle.py` | `/health`, `/ready` і прапорець завершення |
| `faults.py` | `fault("<місце>")` – керована відмова |

Локальний запуск без контейнера потребує інфраструктури з кореневого `docker-compose.yml`.

```sh
uv sync
DATABASE_URL=postgresql://app:app@localhost:5432/app uv run uvicorn app.main:app --reload
```

На Windows цей спосіб не підключається до бази, бо асинхронний драйвер psycopg не працює зі
стандартним циклом подій Windows. Запускайте сервер у Docker (`docker compose up -d app-a`) або у WSL.
