# DPC ЛР6: координатор повернених місць

Web спочатку **резервує повернене конкретне місце поза вільним продажем**, потім надсилає DPC `POST /internal/waitlist/reserves` із окремим `WEB_RESERVE_TOKEN` та `{web_reserve_id,performance_id,seat_id}`. DPC зберігає проєкцію цього резерва, але не продає місце і не випускає квиток. Покупець входить до черги через `POST /v1/waitlist` з `{waitlist_id,performance_id,buyer_id}`; захищений `GET /v1/buyers` повертає всіх користувачів, включно з адміністраторами, для селекту DPC UI, а `GET /v1/waitlist` повертає очікувальні та призначені записи у FIFO-порядку за статусом. Після призначення Web читає `GET /internal/waitlist/assignments/{web_reserve_id}` тим самим токеном: до призначення 404, після — `assignment_id`, `buyer_id`, `performance_id`, `seat_id`, `generation`. Web випускає ticket **один раз за assignment_id**.

Web staff викликає `POST /v1/staff/tickets/{ticket_id}/return` для підтвердженого квитка з одним конкретним місцем. Транзакція переводить booking/ticket у `refunded`, створює `web_returned_seat_reserves` і залишає `available` незмінним: місце не потрапляє у вільний продаж. Після commit Web передає reserve DPC; повтор того самого запиту безпечний, зокрема після збою мережі. `POST /v1/staff/waitlist/reserves/{web_reserve_id}/fulfill` перевіряє DPC assignment і в транзакції створює confirmed booking та valid ticket покупця. Повтор повертає ті самі ID. `GET /v1/staff/waitlist/reserves/{web_reserve_id}` показує стан. Усі три маршрути вимагають staff session. Це адміністративне призначення; фінансове списання з покупця не автоматизовано.

Міграції `033`–`035` додають Web reserve та дозволяють повторне повернення того самого фізичного місця після попереднього призначення. Одночасно може бути тільки один pending reserve цього місця у Web та один ready reserve у DPC. Наскрізний живий дослід із двома послідовними поверненнями: `python experiments/test_web_dpc_return_e2e.py`.

Два процеси `coordinator-a/b` змагаються за один etcd ключ `/roles/assigner` через compare-and-put `CREATE=0` із lease `LEASE_TTL_S=5` секунд. Лідер renew-ить lease приблизно кожні TTL/3 і звіряє ключ. `generation` — **create_revision ключа etcd**, а не час. Новий лідер реєструє його у PostgreSQL через `POST /internal/coordinator/register` з окремим `COORDINATOR_TOKEN`. API приймає лише покоління більше поточного; повтор тієї самої реєстрації ідемпотентний.

Лідер читає першу пару ready reserve/waiting buyer для тієї самої performance і викликає `POST /internal/coordinator/assign`. У **одній транзакції** API блокує рядок `coordination_state`, перевіряє рівність поточних owner/generation, блокує reserve і waitlist, записує assignment, змінює обидва статуси та додає history. Стара або незареєстрована генерація отримує 409, rejected history записується в тій самій транзакції. `assignment_id=assignment:<web_reserve_id>` є стабільним ключем для майбутнього Web ticket. Повтор того самого assignment повертає `replayed=true` без нового ефекту. `GET /v1/coordinator` показує зареєстрованого owner/generation; `GET /v1/history` — послідовність register/assigned/rejected. Обидва вимагають клієнтський Bearer `API_TOKEN`.

Міграція `012_dpc_waitlist.sql` додає `coordination_state`, `waitlist_entries`, `returned_reserves`, `waitlist_assignments`, `coordination_history`. Вона не змінює Web tables `bookings`/`seats`/`tickets`. `GET /v1/coordinator` показує останнє зареєстроване покоління: у короткому проміжку між expiry старої lease і реєстрацією нового лідера показаний owner може вже не мати активної lease; писати з ним усе одно не можна після реєстрації нового покоління.

## Відтворення

```powershell
docker compose up -d --wait postgres
docker compose run --rm migrate
Get-Content -Raw experiments/dpc_lr1_seed.sql | docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U app -d app
docker compose build api coordinator-a
$env:EXECUTION='local'; docker compose up -d --no-deps --force-recreate api
docker compose --profile coordination up -d --no-deps etcd coordinator-a coordinator-b
python experiments/test_dpc_coordination.py
```

Скрипт створює власні `dpc-test-` покупців і імітує **вже виконані Web резерви** через внутрішній контракт. Він чекає першого призначення, зупиняє поточного лідера (`docker compose stop`), вимірює час **від завершення команди stop до першого GET, який бачить новий owner і зареєстроване покоління**, перевіряє друге призначення, stale/unregistered 409, replay, history та запускає старий контейнер у `finally`. Для окремого сценарію паузи можна встановити `$env:FAILOVER_MODE='pause'` перед запуском скрипту; він використовує `pause/unpause` і таке саме вимірювання. Це тест однієї машини/двох контейнерів; machine-level failover (Д6.4) не заявляється. О6.3 та інші Д6.x не обрані.
