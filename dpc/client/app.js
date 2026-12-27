import {call, getToken, newKey, Problem, setToken, waitFinal} from "./api.js";

const $ = id => document.getElementById(id);
const segment = value => encodeURIComponent(value.trim());
const details = (id, value) => { $(id).textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2); };
function message(id, text, kind = "") {
    $(id).textContent = text;
    $(id).className = `result ${kind}`;
}
function errorText(error) {
    if (!(error instanceof Problem)) return error.message;
    const fields = (error.body?.errors ?? []).map(item => `${item.field}: ${item.message}`).join("\n");
    return `Помилка ${error.status}: ${error.body?.detail || error.body?.title || error.message}${fields ? "\n" + fields : ""}`;
}
function form(id, result, action) {
    $(id).addEventListener("submit", async event => {
        event.preventDefault();
        const element = event.currentTarget;
        if (element.dataset.busy) return;
        element.dataset.busy = "true";
        const buttons = [...element.querySelectorAll("button")];
        buttons.forEach(button => { button.disabled = true; });
        message(result, "Виконуємо…");
        try { await action(new FormData(element)); }
        catch (error) { message(result, errorText(error), "error"); }
        finally {
            delete element.dataset.busy;
            buttons.forEach(button => { button.disabled = false; });
        }
    });
}

$("token").value = getToken();
$("token").addEventListener("input", event => setToken(event.target.value));

const performances = [];
const sectors = [];
const buyers = [];
function dateLabel(value) {
    const date = new Date(value);
    return Number.isNaN(date.valueOf()) ? value : date.toLocaleString("uk-UA", {dateStyle: "medium", timeStyle: "short"});
}
function performanceLabel(item) {
    return `${item.event_title} · ${item.venue_name} · ${dateLabel(item.starts_at)} (${item.performance_id})`;
}
function sectorLabel(item) {
    return `${item.name} · ${item.inside}/${item.capacity} зайнято (${item.id})`;
}
function replaceOptions(select, items, label, emptyText) {
    select.replaceChildren(new Option(items.length ? "Оберіть зі списку" : emptyText, ""));
    for (const item of items) select.add(new Option(label(item), item.value));
}
function fillPerformanceOptions() {
    const items = performances.map(item => ({...item, value: item.performance_id}));
    for (const select of [$("scanForm").elements.performance, $("waitlistForm").elements.performance]) {
        replaceOptions(select, items, performanceLabel, "Сеансів не знайдено");
    }
}
function fillSectorOptions() {
    const selectedPerformance = $("scanForm").elements.performance.value;
    const items = sectors.filter(item => !selectedPerformance || item.performance_id === selectedPerformance)
        .map(item => ({...item, value: item.id}));
    const select = $("scanForm").elements.sector;
    replaceOptions(select, items, sectorLabel, selectedPerformance ? "Секторів для цього сеансу не знайдено" : "Секторів не знайдено");
    select.disabled = items.length === 0;
    replaceOptions($("sectorForm").elements.sector, sectors.map(item => ({...item, value: item.id})),
        item => `${item.event_title} · ${item.name} · ${item.inside}/${item.capacity} (${item.id})`, "Секторів не знайдено");
}
$("scanForm").elements.performance.addEventListener("change", fillSectorOptions);
$("scanForm").elements.gate.addEventListener("change", event => {
    const custom = event.target.value === "__other";
    $("customGateLabel").hidden = !custom;
    $("customGateLabel").querySelector("input").required = custom;
});
async function loadCatalogs() {
    try {
        const [performanceReply, sectorReply] = await Promise.all([
            call("GET", "/v1/performances"), call("GET", "/v1/sectors"),
        ]);
        performances.splice(0, performances.length, ...(performanceReply.data.items ?? []));
        sectors.splice(0, sectors.length, ...(sectorReply.data.items ?? []));
        fillPerformanceOptions();
        fillSectorOptions();
    } catch (error) {
        for (const select of [$("scanForm").elements.performance, $("waitlistForm").elements.performance,
            $("scanForm").elements.sector, $("sectorForm").elements.sector]) {
            select.replaceChildren(new Option("Не вдалося завантажити список", ""));
            select.disabled = true;
        }
        message("scanResult", `Не вдалося завантажити сеанси та сектори: ${errorText(error)}`, "error");
    }
}
void loadCatalogs();

async function loadBuyers() {
    const select = $("waitlistForm").elements.buyer;
    select.disabled = true;
    select.replaceChildren(new Option("Завантажуємо покупців…", ""));
    try {
        const {data} = await call("GET", "/v1/buyers");
        buyers.splice(0, buyers.length, ...(data.items ?? []));
        select.replaceChildren(new Option(buyers.length ? "Оберіть покупця" : "Покупців не знайдено", ""));
        for (const buyer of buyers) {
            select.add(new Option(`${buyer.buyer_name} · ${buyer.buyer_role} (${buyer.buyer_id})`, buyer.buyer_id));
        }
        select.disabled = buyers.length === 0;
        const defaultBuyer = buyers.find(buyer => buyer.buyer_id === "usr-bob");
        if (defaultBuyer) select.value = defaultBuyer.buyer_id;
    } catch (error) {
        select.replaceChildren(new Option("Не вдалося завантажити покупців", ""));
        select.disabled = true;
        message("waitlistResult", `Не вдалося завантажити покупців: ${errorText(error)}`, "error");
    }
}
void loadBuyers();

const reasons = {
    accepted: "Прохід зафіксовано.", invalid_ticket: "Квиток недійсний або не знайдений.",
    wrong_performance: "Квиток належить іншому виконанню.", sector_full: "Сектор заповнений.",
};
function showScan(data) {
    details("scanDetails", data);
    const accepted = data.decision?.accepted;
    const id = data.id ?? data.scan_id;
    $("lookupForm").elements.scan.value = id ?? "";
    if (accepted === true) message("scanResult", `Дозволено. ${reasons[data.decision.reason] ?? ""}\nСканування: ${id}`, "success");
    else if (accepted === false) message("scanResult", `Відмовлено. ${reasons[data.decision.reason] ?? data.decision.reason}\nСканування: ${id}`, "error");
    else if (data.state === "failed") message("scanResult", `Технічна помилка перевірки. Сканування: ${id}`, "error");
    else message("scanResult", `Стан: ${data.state}. Сканування: ${id}`);
}

let lastScan = null;
let scanning = false;
async function submitScan(payload) {
    if (scanning) return;
    scanning = true;
    $("scanForm").querySelector("button").disabled = true;
    $("retryScan").disabled = true;
    lastScan = payload;
    $("retryScan").hidden = false;
    $("lookupForm").elements.scan.value = payload.scan_id;
    details("scanDetails", payload);
    try {
        message("scanResult", "Перевіряємо квиток…");
        const reply = await call("POST", "/v1/scans", {body: payload});
        const path = `/v1/scans/${segment(payload.scan_id)}`;
        const result = await waitFinal(path, {onStep: showScan});
        showScan(result);
        if (reply.status === 202) await loadSector(payload.sector_id);
    } catch (error) {
        message("scanResult", `${errorText(error)}\nID: ${payload.scan_id}. Якщо відповідь втрачено, перевірте стан або повторіть той самий запит.`, "error");
    } finally {
        scanning = false;
        $("scanForm").querySelector("button").disabled = false;
        $("retryScan").disabled = false;
    }
}
form("scanForm", "scanResult", data => submitScan({
    scan_id: newKey(), ticket_id: data.get("ticket").trim(),
    gate: (data.get("gate") === "__other" ? data.get("custom_gate") : data.get("gate")).trim(),
    sector_id: data.get("sector"), event_time: new Date().toISOString(),
}));
$("retryScan").onclick = () => lastScan && submitScan(lastScan);
form("lookupForm", "scanResult", async data => {
    const result = await waitFinal(`/v1/scans/${segment(data.get("scan"))}`, {onStep: showScan});
    showScan(result);
});
async function loadSector(id) {
    try {
        const {data} = await call("GET", `/v1/sector/${segment(id)}`);
        message("sectorResult", `${data.name ?? data.id}: усередині ${data.inside} із ${data.capacity}. Вільно: ${data.capacity - data.inside}.`, data.invariant_ok === false ? "error" : "success");
    } catch (error) { message("sectorResult", errorText(error), "error"); }
}
form("sectorForm", "sectorResult", data => loadSector(data.get("sector")));

form("computeForm", "computeResult", async data => {
    const a = Number(data.get("a")), b = Number(data.get("b"));
    const n = Number(data.get("n")), workers = Number(data.get("workers")), chunks = Number(data.get("chunks"));
    const method = data.get("method"), sum = data.get("sum");
    if (a >= b) throw new Error("Початок інтервалу має бути меншим за кінець.");
    if (n < workers * chunks) throw new Error("Кількість інтервалів має бути не меншою за процеси × частини.");
    if (sum !== "local" && chunks !== 1) throw new Error("Для спільної суми оберіть одну частину на процес.");
    const {data: result} = await call("POST", "/v1/compute", {body: {
        a, b, n, workers, method, order: method === "simpson" ? 4 : 2, chunks_per_worker: chunks, sum_mode: sum,
    }});
    message("computeResult", `Очікувані проходи: ${result.value.toFixed(3)}\nЕталон: ${result.reference.toFixed(3)}\nАбсолютна похибка: ${result.error}\nЧас: ${result.time_s.toFixed(3)} с`, "success");
    details("computeDetails", result);
});

form("waitlistForm", "waitlistResult", async data => {
    const {data: result} = await call("POST", "/v1/waitlist", {body: {
        waitlist_id: newKey(), buyer_id: data.get("buyer").trim(), performance_id: data.get("performance").trim(),
    }});
    message("waitlistResult", `Покупця додано до черги. ID: ${result.waitlist_id}`, "success");
    details("waitlistDetails", result);
    await loadWaitlist();
});

async function loadWaitlist() {
    message("waitlistListResult", "Завантажуємо чергу…");
    try {
        const {data} = await call("GET", "/v1/waitlist");
        const items = data.items ?? [];
        const rows = $("waitlistRows");
        rows.replaceChildren();
        if (items.length === 0) {
            const row = rows.insertRow();
            const cell = row.insertCell();
            cell.colSpan = 5;
            cell.textContent = "Черга порожня.";
        }
        for (const item of items) {
            const row = rows.insertRow();
            const buyer = row.insertCell();
            buyer.textContent = `${item.buyer_name} (${item.buyer_id})`;
            const performance = row.insertCell();
            performance.textContent = `${item.event_title} · ${dateLabel(item.starts_at)} · ${item.performance_id}`;
            row.insertCell().textContent = item.status === "waiting" ? "Очікує" : "Місце призначено";
            row.insertCell().textContent = dateLabel(item.created_at);
            row.insertCell().textContent = item.waitlist_id;
        }
        message("waitlistListResult", `У черзі записів: ${items.length}.`, "success");
    } catch (error) {
        message("waitlistListResult", errorText(error), "error");
    }
}
$("refreshWaitlist").onclick = loadWaitlist;
void loadWaitlist();

for (const button of document.querySelectorAll("[data-path]")) {
    button.onclick = async () => {
        if (button.disabled) return;
        const section = button.closest("section");
        const report = section.id === "reports";
        const resultId = report ? "reportResult" : "systemResult";
        button.disabled = true;
        message(resultId, "Завантажуємо…");
        details(report ? "reportDetails" : "systemDetails", "—");
        try {
            const reply = await call(button.dataset.method ?? "GET", button.dataset.path);
            details(report ? "reportDetails" : "systemDetails", reply.data);
            message(resultId, reply.status === 202 ? "Побудову звіту розпочато. Натисніть «Стан і результат звіту», щоб перевірити завершення." : "Дані отримано.", "success");
        } catch (error) { message(resultId, errorText(error), "error"); }
        finally { button.disabled = false; }
    };
}
