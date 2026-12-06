# C01. Кінотеатри й концерти

Спільний проєкт Web і DPC з однією PostgreSQL, Kafka та кореневим Docker Compose.
Підсумки перевірки 12 лабораторних: [інтеграційний звіт](results/integration-2026-12-06.md). Відповідність реальних HTTP-відповідей контрактам: [перевірка OpenAPI](results/openapi-runtime-2026-12-06.md). [Чистий старт, приклади запитів і два проходи](results/clean-start-2026-12-06.md). Карта команд — [experiments/README.md](experiments/README.md).

## Початок роботи

Потрібні Docker із Compose v2.20+ та Python. Перший запуск із кореня проєкту (після `git pull` та одноразового `Copy-Item .env.example .env`):

```powershell
docker compose up -d --build
```

Compose автоматично застосовує міграції та створює топіки; `python experiments/check_foundation.py` перевіряє основу після запуску. Web API: http://localhost:8080; DPC API: http://localhost:8000. PostgreSQL — `localhost:5432` (локальні база/користувач/пароль: `app`), Kafka — `localhost:9094`, Kafka UI — http://localhost:8085.

Додаткові компоненти запускаються профілями `async`, `ray`, `spark`, `coordination`, `monitoring`, `extras`, наприклад `docker compose --profile spark up -d --build`. Для всіх профілів потрібен значний запас оперативної пам'яті. Зупинка без видалення даних: `docker compose --profile '*' down`.

Клієнти запускаються окремо: `python -m http.server 8081 --bind 127.0.0.1 --directory web/client` і `python -m http.server 8083 --bind 127.0.0.1 --directory dpc/client`.

## Структура

| Шлях | Призначення |
|---|---|
| `docker-compose.yml` | Єдиний запуск, порти, спільні PostgreSQL і Kafka |
| `.env.example`, `config/project.env` | Параметри й спільні константи |
| `migrations/` | Спільна схема `001` і версійні міграції обох курсів |
| `web/`, `dpc/` | Компоненти відповідних курсів |
| `experiments/`, `results/` | Відтворювані сценарії та фактичні результати |
| `docs/contracts/` | Контракт команди: таблиці, топіки, порти й запуск |
| `docs/knowledge/`, `AGENTS.md` | Збережені вимоги методичок і розподіл роботи |

## Web ЛР1

Каталог і утримання місць: `GET /v1/events` (виконання; `id` = `performance_id`), `GET /v1/events/{id}/categories`, `POST /v1/holds` (201 + Location, одна транзакція, 10 хвилин), `GET /v1/holds` (курсор), `GET /v1/holds/{id}`; для DPC — `GET /v1/tickets/{code}` (код або `ticket_id`) із Bearer `WEB_API_TOKEN`. У ЛР1–ЛР2 користувач задавався заголовком `X-User-Id` (`usr-alice`, `usr-bob`, `usr-staff`, міграція `020_web_demo_seed.sql`); з ЛР3 його замінює вхід за паролем. Контракт: [web/openapi.yaml](web/openapi.yaml); модель, стани й інваріанти: [docs/contracts/WEB-LR1.md](docs/contracts/WEB-LR1.md); результати й межі перевірки: [results/web-lr1.md](results/web-lr1.md).

```powershell
docker compose up -d --build
Get-Content -Raw experiments/web_lr1_reset.sql | docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U app -d app
python experiments/test_web_lr1.py
Get-Content -Raw experiments/web_dpc_e2e_prepare.sql | docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U app -d app
python experiments/test_web_dpc_e2e.py
npx @redocly/cli lint --config web/redocly.yaml web/openapi.yaml
```

Клієнт: `python -m http.server 8081 --bind 127.0.0.1 --directory web/client`, відкрити http://localhost:8081.

## Web ЛР2

Ідемпотентність і інваріант під конкуренцією: атомарне зменшення залишку, заголовок `Idempotency-Key` для `POST /v1/holds` (повтор повертає збережену відповідь із `Idempotent-Replayed: true`), 409 `request-in-progress`, 503 `overloaded`, точка відмови після commit і клієнтський повтор із тим самим ключем. Міграція `021_web_idempotency.sql`. Контракт і рішення: [docs/contracts/WEB-LR2.md](docs/contracts/WEB-LR2.md); результати: [results/web-lr2.md](results/web-lr2.md).

```powershell
docker compose up -d --build
docker compose restart nginx
Get-Content -Raw experiments/web_lr2_reset.sql | docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U app -d app
python experiments/test_web_lr2.py
node experiments/test_web_lr2_client.mjs
```

## Web ЛР3

Вхід за паролем, сесія в cookie `session` (HttpOnly, SameSite=Lax), власник об'єкта лише з сесії, `PATCH /v1/holds/{id}`, дії персоналу `close-sales` і `open-sales`, захист від міжсайтового запиту (403 `csrf-rejected`). Міграція `022_web_sessions.sql`; заголовок `X-User-Id` більше не приймається. Демо-входи: `alice@example.invalid` / `alice-pass`, `bob@example.invalid` / `bob-pass`, `staff@example.invalid` / `staff-pass`. Контракт і рішення: [docs/contracts/WEB-LR3.md](docs/contracts/WEB-LR3.md); результати: [results/web-lr3.md](results/web-lr3.md).

```powershell
Get-Content -Raw experiments/web_lr2_reset.sql | docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U app -d app
python experiments/test_web_lr3.py
```

Клієнт ЛР3 і далі відкривається на http://localhost:8081 після запуску `python -m http.server 8081 --bind 127.0.0.1 --directory web/client`.

## Web ЛР4–5

ЛР4 проводить асинхронну оплату через transactional outbox, Kafka, publisher,
worker та зовнішній симулятор. ЛР5 доставляє її результат через два WebSocket
gateway з історією, SSE і відновленням після розриву. Контракти:
[ЛР4](docs/contracts/WEB-LR4.md), [ЛР5](docs/contracts/WEB-LR5.md).

```powershell
$env:SIM_REJECT_SHARE = '0'
$env:SIM_ERROR_SHARE = '0'
docker compose --profile async up -d --build nginx publisher worker external-sim gateway-a gateway-b
python experiments/test_web_lr4.py --project cinema-concerts --api http://127.0.0.1:8080 --peer http://127.0.0.1:8002 --sim http://127.0.0.1:8090 --lab3-holds
python experiments/test_web_lr5.py --project cinema-concerts --api http://127.0.0.1:8080 --proxy ws://127.0.0.1:8080 --gateway-a ws://127.0.0.1:8091 --gateway-b ws://127.0.0.1:8092 --load
```

Останній тест потребує пакета Python `websockets`. Для окремої перевірки
відмови симулятора та Jaeger налаштуйте відповідні змінні з контракту ЛР4.

## Web ЛР6

Конкретні місця (ряд і номер) замість лічильника категорії за прапорцем `explicit-seats`, межа повернення до попередньої версії та коректне завершення за SIGTERM (`/ready` 503, дозавершення розпочатих запитів). Міграція `023_web_seats.sql`. Контракт і рішення: [docs/contracts/WEB-LR6.md](docs/contracts/WEB-LR6.md); результати: [results/web-lr6.md](results/web-lr6.md).

```powershell
docker compose up -d --build
docker compose restart nginx
docker compose exec app-a python -m app.seats_admin backfill
docker compose exec app-a python -m app.seats_admin check
python experiments/test_web_lr6.py
docker compose run --rm --no-deps -v "${PWD}/experiments:/srv/experiments" app-a python /srv/experiments/test_web_lr6_shutdown.py
docker compose exec postgres psql -U app -d app -c "UPDATE feature_flags SET enabled = true WHERE name = 'explicit-seats'"
```

Змінні для тестів: `BASES` (адреси екземплярів через кому) і `DATABASE_URL`.

## Контракт команди

Деталі: [контракт Дня 1](docs/contracts/README.md) та [інструкція для учасників і агентів](docs/TEAM-WORKFLOW.md). Усі компоненти використовують одну БД та одного брокера. Топіки: `domain-events`, `notifications`, `ticket-telemetry`. Останній є перейменуванням топіка `scans` із методички; зміст подій входу збережено.

`bookings` — утримання Web, `screenings.id` — спільний `performance_id`. Web ЛР6 зберігає конкретні місця в `seats` і `booking_seats`, залишаючи сумісність зі старим клієнтом категорій. DPC перевіряє і погашає `ticket_id` та веде заповненість секторів. Бізнес-переходи виконують Web/DPC сервіси; координатор перевіряє fencing покоління під час призначення.

Після початку спільної роботи міграцію `001` не змінюємо; нові зміни оформлюємо наступними погодженими міграціями. Команди запуску з README окремих комплектів — довідкові; використовуйте кореневий Compose. Приклади міграцій міської бібліотеки не застосовуються.

Перевірка обмежень схеми та повторної ініціалізації:

```powershell
Get-Content -Raw experiments/foundation_constraints.sql | docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U app -d app
docker compose run --rm migrate
docker compose run --rm broker-init
```

SQL-перевірка відкочує свої тестові дані. Розподіл лабораторних: [TEAM.md](docs/knowledge/TEAM.md); походження каркасів: [UPSTREAM.md](docs/UPSTREAM.md). Вихідні матеріали Andrii Kovtunenko — MIT, оригінальні LICENSE збережено.

## DPC ЛР6

Два координатори використовують etcd lease до 5 с і реєструють покоління на ресурсі призначень. API атомарно перевіряє fencing generation, призначає заздалегідь зарезервоване Web повернене місце покупцю черги та пише history. Локальний дослід показав failover і відхилення старого покоління; живий Web reserve → DPC assignment → Web ticket перевірено двічі на одному місці. [Контракт](docs/contracts/DPC-LR6.md), [результати](results/integration-2026-12-06.md).

## DPC ЛР3

`EXECUTION=ray` передає прийняті scans у Ray tasks; task перевіряє квиток, а API приємник атомарно змінює сектор і записує рішення за `ticket_id`. Одноразовий fault `after_effect_before_ack` показав два виклики приємника й один ефект. [Контракт і команди](docs/contracts/DPC-LR3.md), [дослід](results/dpc-lr3.md).

## DPC ЛР2

`POST /v1/compute` обчислює очікувану кількість проходів за моделлю `λ(t)=120·t·exp(-t/30)`, `0≤t≤90` хв. Параметри: `a`, `b`, `n`, `workers`, `method`, `order`; для досліду гранулярності також `chunks_per_worker`. `sum_mode=none|lock|local` відтворює О2.4 через HTTP. Підтримуються пари `midpoint/2` і `simpson/4`. Відповідь містить `value`, аналітичний `reference`, абсолютну `error`, `time_s`/`wall_s` та `workers`. CPU розрахунок виконується окремими процесами. [Контракт і відтворення](docs/contracts/DPC-LR2.md), [результати](results/dpc-lr2.md).

## DPC ЛР1

API приймає `POST /v1/scans` із Bearer-токеном, повертає 202 та виконує перевірку білета у пулі `WORKERS`. `GET /v1/scans/{scan_id}` показує `queued`, `processing`, `done`, `rejected` або `failed`; `GET /v1/sector/{sector_id}` показує місткість і кількість усередині. Повна черга повертає 429 з `Retry-After: 1`. Ключ погашення — `ticket_id`, тому інший `scan_id` для вже перевіреного білета повертає збережене рішення.

Типовий `TICKET_CHECK_MODE=web` звертається до `GET /v1/tickets/{code}` Web-сервісу; передається `ticket_id`, якщо окремий `ticket_code` не задано. Для ізольованих дослідів є `TICKET_CHECK_MODE=fixture`, який читає лише підготовлені білети з БД. Вимоги до відповіді Web та команди дослідів: [DPC LR1](docs/contracts/DPC-LR1.md). Режим `RESOURCE_MODE=unprotected` дозволений лише разом із fixture і тільки для `dpc-test-` секторів.

## DPC ЛР4–5 та спільний E2E

Spark ЛР4 читає Parquet і порівнює звіт з незалежним еталоном.
Structured Streaming ЛР5 читає `ticket-telemetry`, рахує прийняті проходи
по хвилинних вікнах і зберігає фіналізовані результати. Рішення живого DPC
сканування записується в той самий outbox, звідки publisher передає його до
Kafka. [ЛР4](dpc/docs/LAB4.md), [ЛР5](dpc/docs/LAB5.md).

```powershell
docker compose --profile async --profile spark up -d --build nginx api publisher worker external-sim gateway-a gateway-b spark-master spark-worker-1 spark-worker-2 spark-runner stream
Get-Content -Raw experiments/dpc_lr1_seed.sql | docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U app -d app
python experiments/test_dpc_lab5_e2e.py
python experiments/test_admission_telemetry_e2e.py
```

Для `test_dpc_lab5_e2e.py` спочатку підготуйте набір
`/data/c01-lab5/events-duplicates.jsonl` і надішліть його в Kafka, як описано
в [інтеграційному звіті](results/integration-2026-12-05.md).
