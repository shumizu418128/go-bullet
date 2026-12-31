// 指示の中継(worker/index.js)。Jev には本当には送らない
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({
  resolve: (name, context, next) => (name === "cloudflare:workers" ? { url: "data:text/javascript,export class DurableObject{constructor(ctx){this.ctx=ctx}}", shortCircuit: true } : next(name, context)),
});
const { default: worker, Budget, questions } = await import("../worker/index.js");

const HOST = "https://go-bullet.example";
function setup({ limited = false, daily = "2", key = "himitsu" } = {}) {
  const kept = new Map();
  const budget = new Budget({ storage: { get: async (k) => kept.get(k), put: async (k, v) => kept.set(k, v) } });
  return { TYPESAFE_API_KEY: key, DAILY: daily, PER_USER: { limit: async () => ({ success: !limited }) }, BUDGET: { getByName: () => budget } };
}
const ask = (env, body, headers = {}, path = "/api/order") => worker.fetch(new Request(HOST + path, { method: "POST", headers: { Origin: HOST, ...headers }, body: JSON.stringify(body) }), env);

test("文章だけを Jev に送り、点数だけを返す。1日の上限で止まる", async (t) => {
  const sent = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    sent.push(init);
    return Response.json({ answers: Object.fromEntries(Object.keys(questions()).map((k, i) => [k, { score: i, secret: "x" }])) });
  });
  const env = setup();
  const r = await ask(env, { text: ` 横から\n回れ ${"あ".repeat(300)}`, model: "別のもの" });
  assert.equal(r.status, 200);
  assert.deepEqual(Object.keys((await r.json()).scores), Object.keys(questions()));
  const body = JSON.parse(sent[0].body);
  assert.equal(body.state.order.length, 200);
  assert.ok(body.state.order.startsWith("横から 回れ"));
  assert.equal(body.model, "jev-latest");
  assert.equal((await ask(env, { text: "攻めろ" })).status, 200);
  assert.equal((await ask(env, { text: "攻めろ" })).status, 429);
  assert.equal(sent.length, 2);
});

test("使えない要求は、Jev に送らずに断る", async (t) => {
  const f = t.mock.method(globalThis, "fetch", async () => assert.fail("送ってしまった"));
  assert.equal((await ask(setup(), { text: "攻めろ" }, { Origin: "https://evil.example" })).status, 403);
  assert.equal((await ask(setup(), { text: "  " })).status, 400);
  assert.equal((await ask(setup(), { text: 5 })).status, 400);
  assert.equal((await ask(setup(), { text: "攻めろ" }, {}, "/api/other")).status, 404);
  assert.equal((await ask(setup({ limited: true }), { text: "攻めろ" })).status, 429);
  assert.equal((await ask(setup({ key: "" }), { text: "攻めろ" })).status, 503);
  assert.equal(f.mock.callCount(), 0);
});

test("Jev の失敗は、キーを出さずに伝える", async (t) => {
  t.mock.method(console, "error", () => {});
  for (const fail of [async () => new Response("himitsu", { status: 401 }), async () => { throw new Error("himitsu"); }, async () => Response.json({})]) {
    t.mock.method(globalThis, "fetch", fail);
    const r = await ask(setup(), { text: "攻めろ" });
    assert.equal(r.status, 502);
    assert.ok(!(await r.text()).includes("himitsu"));
  }
});
