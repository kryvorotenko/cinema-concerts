# DPC API

Робочий FastAPI-сервіс спільного проєкту C01. Запускається з кореня командою `docker compose up -d --build api`; залежності PostgreSQL і міграції — за [кореневим README](../../README.md).

`app/scans.py` приймає сканування у bounded queue, `app/compute.py` виконує чисельний розрахунок у процесах, `app/reports.py` і `app/panel.py` надають результати Spark, `app/coordination.py` захищає призначення повернених місць поколінням координатора. Спільні модулі `db.py`, `auth.py`, `metrics.py`, `faults.py` відповідають за БД, токен, метрики та керовані відмови.

Контракт: [DPC OpenAPI](../openapi.yaml). Команди перевірки й фактичні результати: [кореневий README](../../README.md) і [results](../../results/README.md).
