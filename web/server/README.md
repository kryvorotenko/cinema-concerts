> **Довідка з оригінального курсу.** Спільний C01 використовує [кореневий запуск](../../README.md) та [контракт команди](../../docs/contracts/README.md). Нижче можуть згадуватися автономні Compose, порти, бібліотечні приклади й міграції; вони не є налаштуваннями спільного проєкту.

## Web ЛР4

Платіжні маршрути описані в [OpenAPI ЛР4](../openapi.payments.yaml). Для перевірки з кореня репозиторію підніміть окремий Compose-проєкт із власними даними. Тести створюють бронювання, тимчасово зупиняють publisher, активують контрольовані аварії й короткочасно вимикають симулятор.

```powershell
$env:POSTGRES_PORT = '25432'
$env:KAFKA_HOST_PORT = '29094'
$env:APP_A_PORT = '28001'
$env:APP_B_PORT = '28002'
$env:SIM_PORT = '28090'
$env:APP_TAG = 'lab4-verify'
$env:SIM_DELAY_MS = '2000'
$env:SIM_REJECT_SHARE = '0'
$env:SIM_ERROR_SHARE = '0'
docker compose -p yulia-lab4-verify --profile async build app-a external-sim
docker compose -p yulia-lab4-verify --profile async up -d --no-build app-a app-b publisher worker external-sim
python experiments/test_web_lr4.py --project yulia-lab4-verify
$env:SIM_REJECT_SHARE = '1'
docker compose -p yulia-lab4-verify --profile async up -d --no-deps external-sim
python experiments/test_web_lr4.py --project yulia-lab4-verify --reject PaymentsTest.test_business_decline
```

## Web ЛР5

Клієнт стрічки доступний за `http://localhost:8081/notifications.html` після запуску `python -m http.server 8081 --directory web/client` з кореня репозиторію. Він отримує одноразовий квиток за cookie сесії та після перепідключення дочитує сповіщення від останньої застосованої позиції. Обидва шлюзи перевіряють чинність сесій щосекунди й закривають її з’єднання з кодом `1008` після виходу.

Nginx передає `Upgrade` та `Connection` через HTTP/1.1 і має `proxy_read_timeout 60s`. Шлюзи в Compose надсилають WebSocket Ping кожні 10 с та чекають Pong до 10 с. Кожне з’єднання має чергу на 32 позиції. Шлюз завершує його з кодом `1013` після переповнення або якщо запис кадру триває понад 5 с.

Для інтеграційного тесту потрібен Python із пакетом `websockets` та окремий Compose-проєкт із сервісами `nginx`, `publisher`, `worker`, `external-sim` і `SIM_REJECT_SHARE=0`, `SIM_ERROR_SHARE=0`. Запустіть `python experiments/test_web_lr5.py --project <назва> --api http://localhost:8080 --proxy ws://localhost:8080 --gateway-a ws://localhost:8091 --gateway-b ws://localhost:8092` з портами цього проєкту.

# Каркас сервера (приклад на Python 3.14, FastAPI)

Один образ запускає всі процеси, а який саме – задає `command` у `compose.yaml`. Каркас містить налаштування, службові маршрути й допоміжні модулі. Місця для пунктів позначено `TODO (Ox.y)`. Каркас можна доповнювати або замінити
реалізацією іншою мовою ([контракт середовища](../docs/ENVIRONMENT.md#інша-мова)).

| Модуль | Що дає |
|---|---|
| `main.py` | процес API (`app-a`, `app-b`, `app-canary`) і перелік місць для пунктів |
| `gateway.py` | процес шлюзу: `/v1/ws`, читання `notifications` у групі `GROUP_ID` |
| `publisher.py`, `worker.py`, `router.py` | заглушки фонових процесів |
| `config.py` | налаштування й режими дослідів зі змінних середовища |
| `db.py`, `cache.py`, `broker.py` | PostgreSQL, Redis, Kafka (`acks=all`, підтвердження після оброблення) |
| `middleware.py`, `jsonlog.py`, `metrics.py`, `telemetry.py` | `X-Request-ID`, журнал JSON, `/metrics`, траси OpenTelemetry |
| `problems.py` | помилки у форматі Problem Details |
| `service.py`, `lifecycle.py` | `/health`, `/ready` і прапорець завершення |
| `faults.py` | `fault("<місце>")` – керована відмова |

Запуск без контейнера виконується з цього каталогу. Інфраструктура з `compose.yaml` при цьому
має працювати.

```sh
uv sync
DATABASE_URL=postgresql://app:app@localhost:5432/app uv run uvicorn app.main:app --reload
```

На Windows цей спосіб не підключається до бази, бо асинхронний драйвер psycopg не працює зі
стандартним циклом подій Windows. Запускайте сервер у Docker (`docker compose up -d app-a`) або у WSL.
