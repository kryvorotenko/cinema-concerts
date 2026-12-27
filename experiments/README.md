# Перевірки C01

Усі команди виконуються **з кореня** після запуску єдиного спільного Compose-проєкту за [README](../README.md). Скрипти звертаються до справжніх Web/DPC API або запускають окремо позначений контрольний дослід; вони не замінюють предметну операцію симуляцією.

| Загальна перевірка | Команда | Що перевіряє |
|---|---|---|
| Базова конфігурація | `python experiments/check_foundation.py` | спільний Compose, міграції, порти, топіки та схеми |
| Шари застосунку | `python experiments/check_architecture.py` | HTTP-маршрути Web/DPC не виконують SQL і не відкривають з'єднання напряму |
| Інтеграційний сценарій | `python experiments/check_teacher_scenario.py` | Web-квиток → DPC admission, повторний запуск і сектор |
| OpenAPI examples | `python experiments/check_openapi_examples.py` | усі приклади запитів та обов'язкові заголовки |
| OpenAPI runtime | `python experiments/check_openapi_runtime.py` | коди, media type і схеми реальних HTTP-відповідей |
| Граничні дані Web/DPC | `docker compose cp experiments/probe_5xx.py api:/tmp/probe_5xx.py` → `docker compose exec -T api python /tmp/probe_5xx.py` | `PATCH /v1/holds/{id}` і `POST /v1/scans`: керівні символи, Unicode ID, повтори та 160 конкурентних запитів без 5xx |
| Граничні дані інших API | `docker compose cp experiments/probe_api_edges.py api:/tmp/probe_api_edges.py` → `docker compose exec -T api python /tmp/probe_api_edges.py` | вхід, створення броні, курсори, URL, черга очікування, внутрішні маршрути та числові межі |
| Дані панелі DPC ЛР5 | `python experiments/prepare_dpc_panel.py` | готує однаковий JSONL для batch API та Kafka, очікує фіналізації вікон Spark |
| Дані звіту DPC ЛР4 | автоматично сервісом `spark-data-init` під час старту профілю `spark`; вручну: `python experiments/prepare_dpc_report.py` | генерує 100 000 синтетичних Parquet-сканувань, довідник і незалежний еталон у спільному томі; це не реальні Kafka-проходи |
| DPC ЛР1 під навантаженням | `python experiments/test_dpc_queue_full.py` | паралельний клієнт вимірює `/health` за повної черги; зазначте фактичні `WORKERS`, `QUEUE_CAPACITY` та `DPC_LOAD_CLIENTS` (типово 4, 50, 20); сектор `DPC_LOAD_SECTOR` типово `e2e-sector-jazz` |
| DPC ЛР2 чисельний розрахунок | `python experiments/check_teacher_compute.py` | живі запити для `n=5 000 000`, 1/2/4 workers та режимів `none`/`lock`/`local` |

Історичні лабораторні скрипти зберігаються як внутрішні докази й запускаються лише
в межах цього ж кореневого Compose-проєкту за потреби захисту. Окремих Compose-
проектів або окремого середовища для лабораторних немає. `checks.yaml` містить
сценарій для зовнішньої перевірки.

Підготовка панелі потребує запущеного профілю `spark` (`docker compose --profile spark up -d`).
На чистому томі `python experiments/prepare_dpc_panel.py` створює вхідний файл, публікує події
в `ticket-telemetry` та звіряє два контрольні вікна через `/v1/panel` і
`/v1/panel/batch`.
Постійний Spark stream використовує одне з двох ядер worker, щоб пакетний звіт
ЛР4 міг виконуватися одночасно з потоком ЛР5.
