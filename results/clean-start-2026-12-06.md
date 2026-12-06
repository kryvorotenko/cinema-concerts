# Перевірка чистого старту та прикладів OpenAPI — 2026-12-06

## Стенд

Окремий Compose-проєкт `c01-fresh-1206` із новими томами PostgreSQL та Kafka. Запуск однією командою `docker compose -p c01-fresh-1206 up -d --build` із переназначеними портами завершився успішно. Початкову міграцію `001` не змінено; застосовано 21 міграцію, включно з новою `036_dpc_demo_sector.sql`.

## Дані й сценарій

На новій БД перевірено `usr-alice`, `usr-bob`, `usr-staff`, `tkt-demo-1`, `e2e-sector-jazz` (capacity 2). Web `/health` та DPC `/health` повернули 200. `python experiments/check_teacher_scenario.py` із `WEB_BASE` та `DPC_BASE` пройшов сценарій `checks.yaml` двічі поспіль: обидва POST скану отримали 202, стан `done`, заповненість сектору після кожного проходу — 1. Повтор не створив другого ефекту.

## OpenAPI

`python experiments/check_openapi_examples.py` на цьому стенді надіслав усі 10 прикладів тіл запитів із трьох OpenAPI файлів: 2 login, 4 hold, 1 PATCH, 1 payment, 1 compute, 1 scan. Усі отримали передбачені статуси. Перевірено `Set-Cookie: session=`, `Location` та `ETag` на hold, `Location` і `Retry-After` на payment, відсутній `Idempotency-Key` дає 400, а повтор із тим самим ключем дає 201, той самий ID і `Idempotent-Replayed`. Приклад `chosenSeats` дає документований 422, оскільки `explicit-seats` вимкнено на чистому старті. Відсутня категорія дає 404.

## Сервіси й межі

Усі сервіси з `checks.yaml` визначені в Compose (`docker compose --profile '*' config --services`). За командою базового старту запущені `postgres`, `migrate`, `api`, `kafka-ui` та Web-сервіси. `spark-worker-1`, `stream`, координатори, Prometheus і Grafana належать додатковим профілям і за базовою командою не запускаються. Для їхніх перевірок слід запускати профілі `spark`, `coordination`, `monitoring` окремо за README. Їхню готовність на цьому ізольованому стенді цей прогін не підтверджує.

Попередній `check_openapi_runtime.py` охоплює ширше коло відповідей, але на хості зараз відсутній пакет `jsonschema`; тому повтор цього ширшого тесту на новому томі не виконано. Наведені результати стосуються всіх прикладів **запитів** і перелічених заголовків.
