import {call, login, logout, me, Problem} from "./api.js";

const $ = id => document.getElementById(id);
function show(id, text, kind = "") {
    $(id).textContent = text;
    $(id).className = `result ${kind}`;
}
function errorText(error) {
    return error instanceof Problem ? `Помилка ${error.status}: ${error.body?.detail || error.body?.title}` : error.message;
}
function session(person) {
    const staff = person?.role === "staff";
    $("staffActions").disabled = !staff;
    show("session", person ? `${person.name} · ${person.role}${staff ? "" : ". Для повернення увійдіть як персонал."}` : "Увійдіть як персонал, щоб повернути квиток.", staff ? "success" : "");
}
function bind(id, resultId, action) {
    $(id).onsubmit = async event => {
        event.preventDefault();
        const element = event.currentTarget;
        if (element.dataset.busy) return;
        const data = new FormData(element);
        const actionName = event.submitter?.value;
        element.dataset.busy = "true";
        const buttons = [...element.querySelectorAll("button")];
        buttons.forEach(button => { button.disabled = true; });
        show(resultId, "Виконуємо…");
        try { await action(data, actionName); }
        catch (error) {
            show(resultId, errorText(error), "error");
            if (error.status === 401) $("staffActions").disabled = true;
        } finally {
            delete element.dataset.busy;
            buttons.forEach(button => { button.disabled = false; });
        }
    };
}
bind("loginForm", "session", async data => {
    const {data: person} = await login(data.get("login").trim(), data.get("password"));
    $("loginForm").elements.password.value = "";
    session(person);
});
$("logout").onclick = async () => {
    try { await logout(); session(null); }
    catch (error) { show("session", errorText(error), "error"); }
};
bind("returnForm", "returnResult", async data => {
    const ticket = data.get("ticket").trim();
    const {data: result} = await call("POST", `/v1/staff/tickets/${encodeURIComponent(ticket)}/return`);
    $("reserveForm").elements.reserve.value = result.web_reserve_id;
    $("returnDetails").textContent = JSON.stringify(result, null, 2);
    show("returnResult", `Повернення завершено. Резерв передано до черги очікування.\nID резерву: ${result.web_reserve_id}`, "success");
    $("returnForm").elements.confirm.checked = false;
});
bind("reserveForm", "reserveResult", async (data, action) => {
    const reserve = encodeURIComponent(data.get("reserve").trim());
    const path = `/v1/staff/waitlist/reserves/${reserve}`;
    const {data: result} = await call(action === "fulfill" ? "POST" : "GET", path + (action === "fulfill" ? "/fulfill" : ""));
    $("reserveDetails").textContent = JSON.stringify(result, null, 2);
    show("reserveResult", result.status === "issued"
        ? `Новий квиток випущено. ID квитка: ${result.ticket_id}\nID утримання: ${result.booking_id}`
        : `Резерв: ${result.web_reserve_id}\nСтан: ${result.status}\nСинхронізація з DPC: ${result.dpc_notified ? "так" : "ні"}`, "success");
});
me().then(({data}) => session(data)).catch(() => session(null));
