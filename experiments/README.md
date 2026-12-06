# Перевірки C01

Усі команди виконуються **з кореня** після запуску сервісів за [README](../README.md). Фактичні виміри й обмеження — у [results](../results/README.md). Скрипти звертаються до справжніх Web/DPC API або запускають окремо позначений контрольний дослід; вони не замінюють предметну операцію симуляцією.

| Пункти | Команда | Що перевіряє |
|---|---|---|
| Web ЛР1–3 | `python experiments/test_web_lr1.py`; `python experiments/test_web_lr2.py`; `python experiments/test_web_lr3.py` | HTTP-контракт, гонка за місця, сесії та доступ |
| Web ЛР4–5 | `python experiments/test_web_lr4.py --help`; `python experiments/test_web_lr5.py --help` | асинхронна оплата, два gateway та replay; параметри стенда — у довідці скриптів |
| Web ЛР6 | `python experiments/test_web_lr6.py` | конкретні місця; потрібен `DATABASE_URL` та залежності сервера |
| DPC ЛР1–2 | `python experiments/test_dpc_lr1.py`; `python experiments/test_dpc_compute_api.py` | черга, ресурс та чисельний HTTP API |
| DPC ЛР3–6 | `python experiments/test_dpc_ray.py`; `python experiments/test_dpc_lab4_reports.py`; `python experiments/test_dpc_lab5_e2e.py`; `python experiments/test_dpc_coordination.py` | Ray, batch, stream, fencing; відповідні профілі Compose мають працювати |
| Спільний предметний сценарій | `python experiments/test_web_dpc_return_e2e.py` | Web квиток → повернення місця → DPC assignment → новий Web квиток |
| Відповідність OpenAPI | `python experiments/check_openapi_runtime.py` | коди, media type і схеми реальних HTTP-відповідей; потрібні `pyyaml jsonschema httpx` |

Незахищені режими і fault-сценарії запускати на ізольованих тестових даних за командами відповідних `results/*.md`. `checks.yaml` містить заявлені пункти й сценарій для зовнішньої перевірки.
