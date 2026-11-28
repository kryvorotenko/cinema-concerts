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
