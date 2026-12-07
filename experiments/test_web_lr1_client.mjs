// D1.2: JavaScript client against the Python server contract, with a stub HTTP transport.
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

const values = new Map();
globalThis.localStorage = {getItem: key => values.get(`local:${key}`) ?? null};
globalThis.sessionStorage = {
    getItem: key => values.get(`session:${key}`) ?? null,
    setItem: (key, value) => values.set(`session:${key}`, value),
};

const source = await readFile(new URL("../web/client/api.js", import.meta.url), "utf8");
const api = await import(`data:text/javascript,${encodeURIComponent(source)}`);

let calls = [];
globalThis.fetch = async (url, options) => {
    calls.push({url, options});
    if (url.includes("cursor=")) {
        return new Response(JSON.stringify({items: [{id: "hold-2", future_field: true}], next_cursor: null}),
            {status: 200, headers: {"content-type": "application/json"}});
    }
    return new Response(JSON.stringify({items: [{id: "hold-1"}], next_cursor: "opaque+cursor"}),
        {status: 200, headers: {"content-type": "application/json"}});
};
assert.deepEqual((await api.readAllPages("/v1/holds", 1)).map(x => x.id), ["hold-1", "hold-2"]);
assert.equal(calls.length, 2);
assert.equal(calls[0].options.credentials, "include");
assert.equal(calls[0].options.headers["X-User-Id"], undefined);

globalThis.fetch = async () => new Response(JSON.stringify({type: "urn:problem:full", title: "No seats", status: 409}),
    {status: 409, headers: {"content-type": "application/problem+json"}});
await assert.rejects(api.call("POST", "/v1/holds", {body: {category_id: "cat", seats: 2}}), error =>
    error instanceof api.Problem && error.status === 409 && error.body.type === "urn:problem:full");

console.log("JavaScript client contract checks passed (pagination, cookie session, Problem Details)");
