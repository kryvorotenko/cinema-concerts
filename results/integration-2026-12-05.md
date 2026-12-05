# Інтеграційна перевірка C01 — 2026-12-05

Порівняння виконано з `docs/knowledge/requirements.json` і картами
`WEB.md`/`DPC.md`, витягнутими з обох методичок. `requirements.json` зберігає
початковий `status`, тому цей звіт фіксує фактичну перевірку об'єднаного коду.
Гілка перевірки: `codex/integration`; усі 12 лабораторних гілок є її предками.
Стенд: Windows, Docker Desktop, один кореневий Compose, спільні PostgreSQL/Kafka.

| Лабораторна | Ядро методички | Інтеграційна перевірка | Межа доказу |
|---|---|---|---|
| Web 1 | О1.1–О1.4, О1.7 | 41 перевірка HTTP через nginx; Web ticket → DPC 16 перевірок | UI та OpenAPI підтверджені окремими матеріалами гілки |
| Web 2 | О2.1–О2.2 | 25 функціональних перевірок; 300 покупців / 50 місць: 50×201, 250×409 | Бенчмарки додаткових пунктів у `results/web-lr2.md` |
| Web 3 | О3.1–О3.2 | 71 перевірка входу, доступу, CSRF та ролей | UI підтверджений окремим матеріалом гілки |
| Web 4 | О4.1–О4.3 | 10 тестів асинхронної оплати: 8 пройшли, 2 пропущені у загальному запуску; бізнес-відмову окремо перевірено з `SIM_REJECT_SHARE=1` | Jaeger потребує окремого monitoring запуску; код і результати гілки його описують |
| Web 5 | О5.1–О5.2 | WS/SSE, lease, replay, logout; після детермінованого симулятора всі 8 базових сценаріїв і 2 навантажувальні пройшли; 100/100 доставок, 20 з'єднань при рестарті | Перший запуск мав один випадковий `payment.failed` при очікуваному успіху |
| Web 6 | О6.1, О6.3 | 39 перевірок конкретних місць; backfill/check; 15 перевірок SIGTERM/readiness | Rolling під навантаженням — окремий результат гілки |
| DPC 1 | О1.1–О1.4 | 8 паралельних сканувань: 2 прийняті, 6 відхилені, `inside=2`; Web→DPC 16 перевірок | Поріг p95 `/health` при повній черзі — окремий дослід гілки |
| DPC 2 | О2.1, О2.3–О2.4 | HTTP результат із похибкою `1.46e-11`; lost update `29032` проти еталона `86492`, lock/local збігаються; extras Richardson/summation/histogram повторено | Часові серії 1/2/4 процесів — у `results/dpc-lr2.md` |
| DPC 3 | О3.1, О3.3–О3.4 | Ray task і одноразовий crash: `receiver_calls=2`, один ефект, повтор за `ticket_id` без другого входу | Fault використав ізольований DPC fixture |
| DPC 4 | О4.2–О4.3 | 7 тестів еталона, 7 тестів API статусу; Spark звіт: 100 000 Parquet, 9 груп, 80 159 прийнятих, повний збіг з незалежним еталоном | Додаткові великі fault/worker досліди описані в `dpc/docs/LAB4.md` |
| DPC 5 | О5.2, О5.4–О5.5 | 50 Kafka повідомлень → 14 фіналізованих вікон; усі збігаються з batch. Рестарт з тим самим checkpoint; живий Web→DPC→outbox→Kafka→Spark→panel дав один прохід | Для О5.4 на цій інтеграційній гілці не повторювали fault **після commit до checkpoint**; доказ є в `dpc/docs/LAB5.md` |
| DPC 6 | О6.1–О6.2 | Два координатори, failover `0.11 s`, старе/незареєстроване покоління → 409, replay без другого ефекту | Реальний Web reserve → DPC assignment → Web ticket ще не реалізований; тест використовує fixture reserve |

## Виявлені та виправлені стики

- DPC приймає канонічний C01 scan лише з `ticket_id`; додатковий `ticket_code`
  лишився сумісним. Ідемпотентний ефект завжди має ключ `ticket_id`.
- Рішення DPC записує `ticket-telemetry` у спільний outbox у транзакції ефекту;
  publisher надсилає предметне JSON тіло без Web payment envelope. Повторний
  scan того самого ticket не додає другий accepted-прохід.
- Fixture DPC підтримує Web інваріант `available` після підтверджених бронювань.
- Web reset не видаляє booking, на який посилається payment operation.
- Тест WebSocket правильно розбирає UTC `Z` на Python 3.10.
- Тест DPC report враховує атомарний `current.json` pointer після пізнього
  злиття ЛР4.

## Відтворення базового DPC ЛР5 на чистому стенді

Після запуску `spark-runner`, `stream`, `api`, `broker` та міграцій:

```powershell
docker compose cp dpc/tools/generator spark-runner:/tmp/generator
docker compose exec -T spark-runner mkdir -p /data/c01-lab5
docker compose exec -T spark-runner python /tmp/generator/generate_events.py /tmp/generator/events.c01.lab5.json --scenario duplicates --out /data/c01-lab5/events-duplicates.jsonl
docker compose exec -T spark-runner cat /data/c01-lab5/events-duplicates.jsonl | docker compose exec -T broker /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server broker:9092 --topic ticket-telemetry
python experiments/test_dpc_lab5_e2e.py
```

На спільному стенді інтеграційного прогону для цих 50 подій використано
майбутній час 2040 року, щоб старі телеметричні події не впливали на watermark.
Скрипт порівнює саме ключі вікон із незалежного batch файлу; інші живі
вікна в `/v1/panel` не входять до цього порівняння.

## Невиконаний предметний стик

DPC ЛР6 координує тільки проєкцію вже зарезервованого Web місця. У Web зараз
немає операції повернення конкретного місця з вилученням із вільного продажу,
передачі reserve DPC і одноразового випуску квитка за `assignment_id`.
Тому повний бізнес-сценарій черги очікування неможливо заявити перевіреним.
Це окремий предметний контракт у `docs/contracts/DPC-LR6.md`, а не помилка
тестового стенда. Також не заявляємо Д6.4 (відмова кількох фізичних машин).
