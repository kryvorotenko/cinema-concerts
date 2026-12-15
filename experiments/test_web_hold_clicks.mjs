import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("../web/client/index.html", import.meta.url), "utf8");
const actions = html.slice(html.indexOf("        let pending = null;"), html.indexOf("        async function loadHolds()"));
const button = {};
const retry = {};
let requests = 0;
let resolveRequest;
let unknown = false;
class OutcomeUnknown extends Error { constructor(key) { super(); this.key = key; } }
const context = vm.createContext({
    document: {querySelectorAll: () => [button]},
    $: () => retry,
    show() {}, report(error) { throw error; },
    OutcomeUnknown,
    callIdempotent: async (_method, _path, {key}) => {
        requests++;
        if (unknown) throw new OutcomeUnknown(key);
        await new Promise(resolve => { resolveRequest = resolve; });
        return {status: 201, headers: new Headers(), data: {id: "hold-1"}};
    },
    loadCategories: async () => {}, loadHolds: async () => {}, drawSeatMap: async () => {},
});
vm.runInContext(actions, context);
const first = context.hold({seats: 1}, "first");
await context.hold({seats: 1}, "second");
assert.equal(requests, 1);
assert.equal(button.disabled, true);
resolveRequest();
await first;
assert.equal(button.disabled, false);

unknown = true;
await context.hold({seats: 1}, "unknown");
assert.equal(button.disabled, true);
await context.hold({seats: 1}, "new-key");
assert.equal(requests, 2);
unknown = false;
const replay = context.hold({seats: 1}, "unknown");
assert.equal(requests, 3);
resolveRequest();
await replay;
assert.equal(button.disabled, false);
console.log("ok: double click submits once; unknown outcome requires the original key; actions unlock after completion");
