import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/worker.mjs";

const code = "d".repeat(64);
const origin = "https://healer.example.test";
const calls = [];
const env = {
  HEALER_ACCESS_CODE: code,
  AI: {
    async run(model, input) {
      calls.push({ model, input });
      const text = new TextEncoder();
      return new ReadableStream({
        start(controller) {
          const packets = [
            'data: {"choices":[{"delta":{"reasoning_content":"private thought"}}]}\n\n',
            'data: {"choices":[{"delta":{"content":"Plants use "}}]}\n\n',
            'data: {"choices":[{"delta":{"content":"sunlight."}}]}\n\n',
            'data: [DONE]\n\n'
          ];
          for (const packet of packets) {
            const split = Math.floor(packet.length / 2);
            controller.enqueue(text.encode(packet.slice(0, split)));
            controller.enqueue(text.encode(packet.slice(split)));
          }
          controller.close();
        }
      });
    }
  }
};
function call(path, body, headers = {}, bindings = env) {
  return worker.fetch(new Request(origin + "/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: { ...(body === undefined ? {} : { "Content-Type": "application/json" }), ...headers },
    ...(body === undefined ? {} : { body: JSON.stringify(body) })
  }), bindings);
}
async function auth() {
  const login = await call("login", { code, client: "android" });
  assert.equal(login.status, 200);
  assert.match(login.headers.get("Set-Cookie"), /HttpOnly; SameSite=Strict/);
  const data = await login.json();
  return { Authorization: "Bearer " + data.session };
}
test("requires a configured secret and an authenticated caller", async () => {
  assert.equal((await call("status", undefined, {}, {})).status, 503);
  assert.equal((await call("status")).status, 401);
  assert.equal((await call("login", { code: "wrong" })).status, 401);
  const headers = await auth();
  assert.equal((await call("status", undefined, headers)).status, 200);
  assert.equal((await call("chat", { prompt: "test" }, { Authorization: headers.Authorization + "1" })).status, 401);
});
test("forwards bounded history and streams only model answer content", async () => {
  const headers = await auth();
  const response = await call("chat", { prompt: "How does photosynthesis work?", history: [["I have a biology exam", "Let's review."]] }, headers);
  assert.equal(response.status, 200);
  const output = (await response.text()).trim().split("\n").map(JSON.parse);
  assert.equal(output.at(-1).text, "Plants use sunlight.");
  assert.equal(output.at(-1).done, true);
  assert.equal(output.some(item => item.text?.includes("private thought")), false);
  assert.equal(calls.at(-1).input.store, false);
  assert.match(calls.at(-1).input.messages[1].content, /biology/);
  assert.equal(calls.at(-1).model, "@cf/qwen/qwen3.8-27b");
});
test("blocks cross-origin writes and oversized input", async () => {
  const headers = await auth();
  assert.equal((await call("chat", { prompt: "test" }, { ...headers, Origin: "https://other.example.test" })).status, 403);
  assert.equal((await call("chat", { prompt: "x".repeat(2001) }, headers)).status, 400);
});
test("routes explicit safety cues before sending content to the provider", async () => {
  const headers = await auth();
  const before = calls.length;
  const reply = await call("chat", { prompt: "I don't want to live anymore" }, headers);
  assert.match(await reply.text(), /trusted adult/);
  assert.equal(calls.length, before);
});
