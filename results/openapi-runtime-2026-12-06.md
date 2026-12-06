# Перевірка відповідності виконуваних API до OpenAPI — 2026-12-06

Запущено зовнішні запити до nginx `localhost:8080` і DPC `localhost:8000`.
`experiments/check_openapi_runtime.py` читає `web/openapi.yaml`,
`web/openapi.payments.yaml` та `dpc/openapi.yaml`, перевіряє для кожної відповіді
заявлений status, очікуваний успішний status, media type, наявність опису тіла
і JSON Schema через `jsonschema`. Також окремо зіставлено **кожен оголошений
method/path** з фактичною схемою FastAPI; Web `/metrics` є діючим маршрутом,
навмисно прихованим з автоматично згенерованої схеми.

Перший прогін знайшов два справжні розходження:

1. Web OpenAPI помилково оголошував `POST /v1/staff/waitlist/reserves/{id}`;
   фактичний маршрут — `POST .../{id}/fulfill`. Контракт виправлено.
2. DPC OpenAPI оголошував `/ready`, якого API не має. Маршрут вилучено з
   контракту; `/health` залишається живим.

Після цього виявлено вісім відповідей, чиї тіла не були описані в DPC
контракті. Додано схеми для результату compute, історії, опублікованого
звіту, запуску звіту, Prometheus text та Problem Details для помилок.

**Підсумок:** 46 HTTP-відповідей пройшли перевірку status/media type/body/schema;
усі оголошені method/path існують; обидва OpenAPI файли Web і DPC проходять
Redocly lint (залишаються рекомендаційні попередження про localhost та
публічні метрики/health). Окремий `test_web_dpc_return_e2e.py` раніше
перевірив успішні staff return/fulfill; поточний probe перевіряє їхні
відмови й відповідність кодів.

Відтворення на запущеному Compose:

```powershell
python -m pip install pyyaml jsonschema httpx
python experiments/check_openapi_runtime.py
npx --yes @redocly/cli lint web/openapi.yaml
npx --yes @redocly/cli lint web/openapi.payments.yaml
npx --yes @redocly/cli lint dpc/openapi.yaml
```

Це перевірка задокументованих маршрутів і вибірки успішних/помилкових
відповідей. Вона не стверджує, що перебрано всі можливі значення тіл запиту
або всі гілки помилок.
