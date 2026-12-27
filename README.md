# C01. Кінотеатри й концерти

Спільний проєкт Web і DPC з однією PostgreSQL, Kafka та кореневим Docker Compose.
Команди для перевірки спільного проєкту — в [experiments/README.md](experiments/README.md).

## Початок роботи

Потрібні Docker Desktop/Engine з Compose v2.20+, Python 3.14+ і Node.js 20+. Орієнтир для запуску: 8 фізичних ядер і 16 ГБ RAM. Мінімум для базового стека — 4 ГБ RAM; для всіх профілів — 12 ГБ RAM. Перед запуском встановіть залежності перевірок: `python -m pip install -r requirements-checks.txt`.

Перший запуск із кореня проєкту (після `git pull` та одноразового `Copy-Item .env.example .env`):

```powershell
docker compose up -d --build
```

Compose автоматично застосовує міграції, заповнює місця після Web ЛР6 та створює топіки; `python experiments/check_foundation.py` перевіряє основу після запуску. Web API: http://localhost:8080; DPC API: http://localhost:8000. PostgreSQL — `localhost:5432` (локальні база/користувач/пароль: `app`), Kafka — `localhost:9094`, Kafka UI — http://localhost:8085.

Додаткові компоненти запускаються профілями `async`, `ray`, `spark`, `coordination`, `monitoring`, `extras` як частини цього ж спільного проєкту; для повного стека використовується `docker compose --profile '*' up -d --build`. Для всіх профілів потрібен значний запас оперативної пам'яті. Зупинка без видалення даних: `docker compose --profile '*' down`.

Клієнтський статичний ресурс є допоміжною частиною спільного проєкту й за потреби відкривається через `python -m http.server 8081 --bind 127.0.0.1 --directory web/client`.

## Інтерфейси для ручної перевірки

Запустіть статичні клієнти з кореня у двох терміналах:

```powershell
python -m http.server 8081 --bind 127.0.0.1 --directory web/client
python -m http.server 8083 --bind 127.0.0.1 --directory dpc/client
```

- http://localhost:8081 — каталог, утримання та ID випущених квитків;
  `payments.html` — оплата, `notifications.html` — сповіщення.
- http://localhost:8083 — форми сканування, пошуку сканування, стану сектора,
  чисельного розрахунку, черги очікування; кнопки звітів, панелі, координатора,
  історії, health та metrics. JSON запитів формується автоматично.
- http://localhost:8081/returns.html — повернення квитка, читання резерву та
  випуск квитка покупцю черги. Потрібна Web-сесія staff
  (`staff@example.invalid` / `staff-pass`); вона спільна з іншими Web-вкладками.

Сканування автоматично створює `scan_id` і UTC `event_time`, опитує кінцевий
стан через GET кожні 500 мс і показує рішення та причину. Повтор тієї самої
спроби зберігає ID й тіло. Демо: `tkt-demo-1`, сектор `e2e-sector-jazz`, ворота A.
Сектор за замовчуванням стосується лише джазового виконання. Кнопки блокуються
на час запиту. Помилки API відображаються на відповідній формі.

Для оплати потрібен профіль `async`; для призначення резервів — `coordination`;
для звітів і потокової панелі — `spark` та підготовлені дані за командами нижче.
Повернення підтримує один дійсний квиток з одним конкретним місцем, утримує
місце поза вільним продажем і передає його DPC. Внутрішні API реєстрації
поколінь, призначення та приймання результатів не виносяться в клієнт.

Браузерна перевірка: дозволений і відхилений scan, повтор без зміни occupancy,
чисельний розрахунок, додавання до waitlist, staff login і повернення квитка
з автоматичним заповненням reserve ID. З профілем coordination перевірено
призначення місця, читання резерву, випуск нового квитка та повторний випуск
з тим самим ticket ID. За вимкненого Spark перевірено показ
503 без помилкового повідомлення про готовий звіт. Перевірено синтаксис
`node --check dpc/client/app.js` та `node --check web/client/returns.js`.

## Структура

| Шлях | Призначення |
|---|---|
| `docker-compose.yml` | Єдиний запуск, порти, спільні PostgreSQL і Kafka |
| `.env.example`, `config/project.env` | Параметри й спільні константи |
| `migrations/` | Спільна схема `001` і версійні міграції обох курсів |
| `web/`, `dpc/` | Компоненти відповідних курсів |
| `experiments/` | Відтворювані сценарії перевірки |
| `docs/contracts/` | Контракт команди: таблиці, топіки, порти й запуск |
| `docs/knowledge/`, `AGENTS.md` | Збережені вимоги методичок і розподіл роботи |

## Шари застосунку та матеріали захисту

HTTP-маршрути у `web/server/app/` і `dpc/api/app/` приймають запит,
застосовують залежності авторизації та передають дію сервісу. Сервіси
відповідають за предметні перевірки й межі транзакцій; повторно вживані
запити до PostgreSQL винесено в модулі репозиторіїв. Наприклад, каталог проходить через
`catalog.py` → `catalog_service.py` → `catalog_repository.py`, а панель DPC —
через `panel.py` → `panel_service.py` → `panel_repository.py`. Сканування
розділене між `scans.py`, `scan_service.py` і репозиторіями стану та ефектів;
Spark-звіт — між `reports.py`, `reports_service.py` і `reports_repository.py`.
Платіжний воркер виконує зовнішній виклик між двома транзакціями
`payment_worker_repository.py`. Воркер, Spark і
координатори є окремими процесами в тому самому Compose-проєкті.

Цей README задає спільний порядок запуску та пояснює зв'язок курсів:
Web випускає білет, DPC погашає його, публікує подію входу й формує аналітику.
Предметні контракти розміщені в `docs/contracts/`; результати дослідів Spark
і Streaming — у [DPC ЛР4](dpc/docs/LAB4.md) та [DPC ЛР5](dpc/docs/LAB5.md).
Основні матеріали захисту ведемо українською; `docs/knowledge/` зберігає
робочі витяги з методичок і не є лабораторним звітом.

## Перевірка спільного проєкту

Усі Web і DPC компоненти працюють як один проєкт на спільному Compose-стеку. Після
`docker compose up -d --build` перевірки виконуються з кореня:

```powershell
python -m pip install -r requirements-checks.txt
python experiments/check_foundation.py
python experiments/check_architecture.py
python experiments/check_teacher_scenario.py
python experiments/check_openapi_examples.py
python experiments/check_openapi_runtime.py
```

Профіль `spark` автоматично готує синтетичний Parquet-набір DPC ЛР4 (100 000
сканувань), його довідник і незалежний еталон у сервісі `spark-data-init` до
запуску Spark runner. Дані генеруються один раз у спільний том `data` і
зберігаються між перезапусками. Це лабораторний набір, він не містить реальних
проходів із Kafka. Потокова панель DPC ЛР5, як і раніше, потребує окремого
вхідного JSONL, який подає команда:

```powershell
docker compose --profile spark up -d --build
python experiments/prepare_dpc_panel.py
```

Щоб вручну перевідтворити Parquet-набір, виконайте
`python experiments/prepare_dpc_report.py`.

Під час `POST /v1/reports/main/refresh` Spark створює незалежний Python-еталон
для тих самих Parquet-даних і публікує його разом зі звітом. На чистому томі
`GET /v1/reports/main/reference` стає доступним після завершення refresh.

`checks.yaml` містить шляхи до всіх потрібних OpenAPI-файлів. Підготовчі
команди виконуються окремо: поточна схема перевіряльника не приймає shell-команду
в `dpc.panel.prepare`.

Для повного стека всіх профілів використовується та сама команда з
`--profile '*'`. Окремі Compose-проєкти й окремі запуски лабораторних не
використовуються. Web-клієнт за потреби відкривається через nginx; статичний
клієнт можна переглянути командою `python -m http.server 8081 --bind 127.0.0.1 --directory web/client`.

## Web ЛР1

Відповіді списку й читання утримань містять `ticket: {id, code, status}` або
`null`, якщо квиток ще не випущено. Клієнт показує ці дані в колонці «Квиток»;
для DPC сканування використовується `ticket.id`. Доступ залишається лише власнику
утримання. Зміна адитивна, міграція не потрібна.
Жива перевірка: 20 записів списку та їх читання відповідають OpenAPI;
`bk-demo-1` повертає `tkt-demo-1`, невипущені квитки — `null`, читання
утримання Аліси від імені Боба повертає 404.

Каталог і утримання місць: `GET /v1/events` (виконання; `id` = `performance_id`), `GET /v1/events/{id}/categories`, `POST /v1/holds` (201 + Location, одна транзакція, 10 хвилин), `GET /v1/holds` (курсор), `GET /v1/holds/{id}`; для DPC — `GET /v1/tickets/{code}` (код або `ticket_id`) із Bearer `WEB_API_TOKEN`. У ЛР1–ЛР2 користувач задавався заголовком `X-User-Id` (`usr-alice`, `usr-bob`, `usr-staff`, міграція `020_web_demo_seed.sql`); з ЛР3 його замінює вхід за паролем. Контракт: [web/openapi.yaml](web/openapi.yaml); модель, стани й інваріанти: [docs/contracts/WEB-LR1.md](docs/contracts/WEB-LR1.md).

Клієнт: `python -m http.server 8081 --bind 127.0.0.1 --directory web/client`, відкрити http://localhost:8081.

## Web ЛР2

Клієнт блокує повторне створення утримання до завершення запиту й оновлення списків.
За невідомого результату дозволено повтор лише зі збереженим ключем.
Перевірено `node experiments/test_web_hold_clicks.mjs` (подвійне натискання та
невідомий результат) і `node experiments/test_web_lr2_client.mjs` (9 перевірок повторів).
Перевірка подвійного натискання виконує клієнтський обробник із підставленим API;
це не перевірка браузера або живого сервера.

Ідемпотентність і інваріант під конкуренцією: атомарне зменшення залишку, заголовок `Idempotency-Key` для `POST /v1/holds` (повтор повертає збережену відповідь із `Idempotent-Replayed: true`), 409 `request-in-progress`, 503 `overloaded`, точка відмови після commit і клієнтський повтор із тим самим ключем. Міграція `021_web_idempotency.sql`. Контракт і рішення: [docs/contracts/WEB-LR2.md](docs/contracts/WEB-LR2.md).

## Web ЛР3

Вхід за паролем, сесія в cookie `session` (HttpOnly, SameSite=Lax), власник об'єкта лише з сесії, `PATCH /v1/holds/{id}`, дії персоналу `close-sales` і `open-sales`, захист від міжсайтового запиту (403 `csrf-rejected`). Міграція `022_web_sessions.sql`; заголовок `X-User-Id` більше не приймається. Демо-входи: `alice@example.invalid` / `alice-pass`, `bob@example.invalid` / `bob-pass`, `staff@example.invalid` / `staff-pass`. Контракт і рішення: [docs/contracts/WEB-LR3.md](docs/contracts/WEB-LR3.md).

Клієнт ЛР3 і далі відкривається на http://localhost:8081 після запуску `python -m http.server 8081 --bind 127.0.0.1 --directory web/client`.

## Web ЛР4–5

ЛР4 проводить асинхронну оплату через transactional outbox, Kafka, publisher,
worker та зовнішній симулятор. ЛР5 доставляє її результат через два WebSocket
gateway з історією, SSE і відновленням після розриву. Контракти:
[ЛР4](docs/contracts/WEB-LR4.md), [ЛР5](docs/contracts/WEB-LR5.md).

Для WebSocket-перевірок пакет `websockets` встановлюється разом з іншими залежностями через `requirements-checks.txt`.

## Web ЛР6

Конкретні місця (ряд і номер) замість лічильника категорії за прапорцем `explicit-seats`, межа повернення до попередньої версії та коректне завершення за SIGTERM (`/ready` 503, дозавершення розпочатих запитів). Міграція `023_web_seats.sql`. Контракт і рішення: [docs/contracts/WEB-LR6.md](docs/contracts/WEB-LR6.md).

Змінні для тестів: `BASES` (адреси екземплярів через кому) і `DATABASE_URL`.

## Контракт команди

Деталі: [контракт Дня 1](docs/contracts/README.md) та [інструкція для учасників і агентів](docs/TEAM-WORKFLOW.md). Усі компоненти використовують одну БД та одного брокера. Топіки: `domain-events`, `notifications`, `ticket-telemetry`. Останній є перейменуванням топіка `scans` із методички; зміст подій входу збережено.

`bookings` — утримання Web, `screenings.id` — спільний `performance_id`. Web ЛР6 зберігає конкретні місця в `seats` і `booking_seats`, залишаючи сумісність зі старим клієнтом категорій. DPC перевіряє і погашає `ticket_id` та веде заповненість секторів. Бізнес-переходи виконують Web/DPC сервіси; координатор перевіряє fencing покоління під час призначення.

Після початку спільної роботи міграцію `001` не змінюємо; нові зміни оформлюємо наступними погодженими міграціями. Усі компоненти використовують кореневий Compose. Приклади міграцій міської бібліотеки не застосовуються.

Перевірка обмежень схеми та повторної ініціалізації:

```powershell
Get-Content -Raw experiments/foundation_constraints.sql | docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U app -d app
docker compose run --rm migrate
```

SQL-перевірка відкочує свої тестові дані. Розподіл лабораторних: [TEAM.md](docs/knowledge/TEAM.md); походження каркасів: [UPSTREAM.md](docs/UPSTREAM.md). Вихідні матеріали Andrii Kovtunenko — MIT, оригінальні LICENSE збережено.

## DPC ЛР1

API приймає `POST /v1/scans` із Bearer-токеном, повертає 202 та виконує перевірку білета у пулі `WORKERS`. `GET /v1/scans/{scan_id}` показує `queued`, `processing`, `done`, `rejected` або `failed`; `GET /v1/sector/{sector_id}` показує місткість і кількість усередині. Повна черга повертає 429 з `Retry-After: 1`. Ключ погашення — `ticket_id`, тому інший `scan_id` для вже перевіреного білета повертає збережене рішення.

DPC-клієнт використовує списки `GET /v1/performances` і `GET /v1/sectors` для випадаючих полів сеансу й сектора на сторінках сканування, заповненості та черги очікування. Варіанти воріт A/B/C — швидкий вибір у UI; пункт «Інші…» приймає власну назву, бо окремого довідника воріт у БД немає.

Типовий `TICKET_CHECK_MODE=web` звертається до `GET /v1/tickets/{code}` Web-сервісу; передається `ticket_id`, якщо окремий `ticket_code` не задано. Для ізольованих дослідів є `TICKET_CHECK_MODE=fixture`, який читає лише підготовлені білети з БД. Вимоги до відповіді Web та команди дослідів: [DPC LR1](docs/contracts/DPC-LR1.md). Режим `RESOURCE_MODE=unprotected` дозволений лише разом із fixture і тільки для `dpc-test-` секторів.

## DPC ЛР2

`POST /v1/compute` обчислює очікувану кількість проходів за моделлю `λ(t)=120·t·exp(-t/30)`, `0≤t≤90` хв. Параметри: `a`, `b`, `n`, `workers`, `method`, `order`; для досліду гранулярності також `chunks_per_worker`. `sum_mode=none|lock|local` відтворює О2.4 через HTTP. Підтримуються пари `midpoint/2` і `simpson/4`. Відповідь містить `value`, аналітичний `reference`, абсолютну `error`, `time_s`/`wall_s` та `workers`. CPU розрахунок виконується окремими процесами. [Контракт і відтворення](docs/contracts/DPC-LR2.md).

## DPC ЛР3

`EXECUTION=ray` передає прийняті scans у Ray tasks; task перевіряє квиток, а API приємник атомарно змінює сектор і записує рішення за `ticket_id`. Одноразовий fault `after_effect_before_ack` показав два виклики приємника й один ефект. [Контракт і команди](docs/contracts/DPC-LR3.md).

## DPC ЛР4–5 та спільний E2E

Spark ЛР4 читає Parquet і порівнює звіт з незалежним еталоном.
Structured Streaming ЛР5 читає `ticket-telemetry`, рахує прийняті проходи
по хвилинних вікнах і зберігає фіналізовані результати. Рішення живого DPC
сканування записується в той самий outbox, звідки publisher передає його до
Kafka. [ЛР4](dpc/docs/LAB4.md), [ЛР5](dpc/docs/LAB5.md).

## DPC ЛР6

Два координатори використовують etcd lease до 5 с і реєструють покоління на ресурсі призначень. API атомарно перевіряє fencing generation, призначає заздалегідь зарезервоване Web повернене місце покупцю черги та пише history. Локальний дослід показав failover і відхилення старого покоління; живий Web reserve → DPC assignment → Web ticket перевірено двічі на одному місці. [Контракт](docs/contracts/DPC-LR6.md).

DPC UI показує поточні записи черги через `GET /v1/waitlist`; кнопка «Оновити чергу» перечитує стани `waiting` та `assigned`, а після додавання покупця список оновлюється автоматично.

