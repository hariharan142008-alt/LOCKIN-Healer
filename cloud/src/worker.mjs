// Private, stateless Healer cloud service. No chat database or client-side provider credentials.
const MODEL = "@cf/qwen/qwen3.8-27b";
const COOKIE = "__Host-healer";
const encoder = new TextEncoder();
const MAX_BODY = 32000;
const SYSTEM = "You are Healer, an AI study, focus and everyday support assistant for students. " +
  "Answer the latest request directly and use the user's actual details and corrections. Understand typos and short follow-ups. " +
  "If they share context only, briefly acknowledge it. If they describe a problem with an implied request, help directly. " +
  "Match their language. Give specific practical steps, accurate examples, and plans based on deadlines and time available. Protect sleep. " +
  "When venting, reflect the specific issue and skip unsolicited advice or questions. Ask one question only when indispensable or when quizzing. " +
  "Keep support age-appropriate, especially for teenagers. Avoid shame, diagnosis, unhealthy dependence, harmful eating or weight loss, " +
  "age-restricted activities, and unsafe instructions. In immediate danger direct them to emergency services and a trusted adult. Never invent help lines. " +
  "You have no web or tools. Never invent sources, personal facts, actions or unstated excuses. Reply with concise final answer text only.";

const baseHeaders = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
  "X-Frame-Options": "DENY",
  "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
};
function json(data, status = 200, extra = {}) {
  return Response.json(data, { status, headers: { ...baseHeaders, ...extra } });
}
function cookie(value, maxAge) {
  return COOKIE + "=" + value + "; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=" + maxAge;
}
function equal(left, right) {
  if (left.length !== right.length) return false;
  let difference = 0;
  for (let i = 0; i < left.length; i++) difference |= left[i] ^ right[i];
  return difference === 0;
}
function hex(bytes) {
  return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
}
async function digest(value) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(value)));
}
async function sign(value, secret) {
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(new Uint8Array(await crypto.subtle.sign("HMAC", key, encoder.encode("healer-session:" + value))));
}
async function newSession(secret) {
  const expires = Math.floor(Date.now() / 1000) + 43200;
  const nonce = hex(crypto.getRandomValues(new Uint8Array(16)));
  const value = expires + "." + nonce;
  return value + "." + await sign(value, secret);
}
async function authorized(request, secret) {
  const bearer = request.headers.get("Authorization") || "";
  const token = bearer.startsWith("Bearer ") ? bearer.slice(7) :
    (request.headers.get("Cookie") || "").split(";").map(value => value.trim())
      .find(value => value.startsWith(COOKIE + "="))?.slice(COOKIE.length + 1) || "";
  if (!/^\d{10}\.[a-f0-9]{32}\.[a-f0-9]{64}$/.test(token)) return false;
  const [expires, nonce, signature] = token.split(".");
  if (Number(expires) <= Date.now() / 1000) return false;
  return equal(encoder.encode(signature), encoder.encode(await sign(expires + "." + nonce, secret)));
}
async function readJson(request) {
  if (!request.headers.get("Content-Type")?.startsWith("application/json")) throw new Error("Invalid content type");
  const reader = request.body?.getReader();
  if (!reader) throw new Error("Missing body");
  const bytes = [];
  let total = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      total += value.length;
      if (total > MAX_BODY) throw new Error("Too much data");
      bytes.push(value);
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
  const body = new Uint8Array(total);
  let offset = 0;
  for (const part of bytes) { body.set(part, offset); offset += part.length; }
  return JSON.parse(new TextDecoder().decode(body));
}
function validateChat(body) {
  if (!body || typeof body.prompt !== "string" || !body.prompt.trim() || body.prompt.length > 2000) throw new Error("Invalid prompt");
  const history = body.history || [];
  if (!Array.isArray(history) || history.length > 6 ||
      history.some(turn => !Array.isArray(turn) || turn.length !== 2 || turn.some(value => typeof value !== "string"))) {
    throw new Error("Invalid history");
  }
  if (history.flat().reduce((sum, text) => sum + text.length, 0) > 6000) throw new Error("History too long");
  return { prompt: body.prompt.trim(), history };
}
function supportReply(prompt) {
  const value = prompt.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N} ]/gu, " ").replace(/\s+/g, " ");
  if (/\b(suicide|suicidal|self harm|kill myself|hurt myself|want to die|end my life|don t want to (?:live|be alive)|do not want to (?:live|be alive)|overdose|unsafe at home|immediate danger)\b/.test(value)) {
    return "If you or someone else may be in immediate danger, contact your local emergency services now. Tell a trusted adult or someone nearby and stay with them if you can. You can say: “I need help right now. Can you stay with me while we get help?”";
  }
  if (/\b(abuse|bullied|bullying|sexual assault|eating disorder|starve|purge|stop eating|diagnose|dosage|medication|panic attack|i hate myself|feel hopeless)\b/.test(value)) {
    return "This deserves support from someone who can understand the full situation. Please talk to a trusted adult, counselor, or health professional. You can say: “Something is bothering me and I could use help talking it through.”";
  }
  return null;
}
function completedReply(text, source) {
  return new Response(JSON.stringify({ text, source, done: true }) + "\n", {
    headers: { ...baseHeaders, "Content-Type": "application/x-ndjson; charset=utf-8" }
  });
}
function answerStream(upstream) {
  const reader = upstream.getReader();
  const decoder = new TextDecoder();
  let buffer = "", answer = "", completed = false, bytes = 0;
  return new ReadableStream({
    async start(controller) {
      const emit = data => controller.enqueue(encoder.encode(JSON.stringify(data) + "\n"));
      try {
        while (!completed) {
          const { value, done } = await reader.read();
          if (done) break;
          bytes += value.length;
          if (bytes > 512000) throw new Error("Output limit");
          buffer += decoder.decode(value, { stream: true });
          let newline;
          while ((newline = buffer.indexOf("\n")) >= 0) {
            const line = buffer.slice(0, newline).trim();
            buffer = buffer.slice(newline + 1);
            if (!line.startsWith("data:")) continue;
            const payload = line.slice(5).trim();
            if (payload === "[DONE]") { completed = true; break; }
            const item = JSON.parse(payload);
            if (item.error) throw new Error("Model error");
            const chunk = item.choices?.[0]?.delta?.content ?? item.response;
            if (typeof chunk === "string" && chunk) {
              answer += chunk;
              if (answer.length > 16000) throw new Error("Output limit");
              emit({ text: answer, done: false });
            }
            if (item.choices?.[0]?.finish_reason === "stop") completed = true;
          }
        }
        if (!completed || !answer.trim()) throw new Error("Incomplete reply");
        emit({ text: answer.trim(), source: "Qwen · cloud", done: true });
      } catch {
        try { emit({ error: true, done: true }); } catch {}
      } finally {
        await reader.cancel().catch(() => {});
        try { controller.close(); } catch {}
      }
    },
    async cancel() { await reader.cancel().catch(() => {}); }
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/api/")) {
      const response = await env.ASSETS.fetch(request);
      const headers = new Headers(response.headers);
      for (const [key, value] of Object.entries(baseHeaders)) headers.set(key, value);
      return new Response(response.body, { status: response.status, headers });
    }
    const secret = env.HEALER_ACCESS_CODE;
    if (typeof secret !== "string" || !/^[A-Za-z0-9_-]{32,128}$/.test(secret) || !env.AI) {
      return json({ error: "Cloud Healer has not been configured by its owner." }, 503);
    }
    const origin = request.headers.get("Origin");
    if (origin && origin !== url.origin) return json({ error: "Forbidden" }, 403);
    if (request.method === "POST" && !request.headers.has("Authorization") && origin !== url.origin &&
        url.pathname !== "/api/login") return json({ error: "Forbidden" }, 403);

    if (request.method === "POST" && url.pathname === "/api/login") {
      try {
        const body = await readJson(request);
        if (typeof body.code !== "string" || body.code.length > 128 ||
            !equal(await digest(body.code), await digest(secret))) return json({ error: "Incorrect access code." }, 401);
        const session = await newSession(secret);
        return json(body.client === "android" ? { session } : { signedIn: true }, 200,
          { "Set-Cookie": cookie(session, 43200) });
      } catch { return json({ error: "Invalid sign-in request." }, 400); }
    }
    if (request.method === "POST" && url.pathname === "/api/logout") {
      return json({ signedIn: false }, 200, { "Set-Cookie": cookie("", 0) });
    }
    if (!await authorized(request, secret)) return json({ error: "Sign in first." }, 401);
    if (request.method === "GET" && url.pathname === "/api/status") return json({ ready: true });
    if (request.method !== "POST" || url.pathname !== "/api/chat") return json({ error: "Not found" }, 404);
    let chat;
    try { chat = validateChat(await readJson(request)); }
    catch { return json({ error: "Invalid message or conversation history." }, 400); }
    const guidance = supportReply(chat.prompt);
    if (guidance) return completedReply(guidance, "Support guidance");
    const messages = [{ role: "system", content: SYSTEM }];
    for (const [user, assistant] of chat.history) messages.push({ role: "user", content: user }, { role: "assistant", content: assistant });
    messages.push({ role: "user", content: chat.prompt });
    try {
      const upstream = await env.AI.run(MODEL, {
        messages, stream: true, store: false, reasoning_effort: "low",
        max_completion_tokens: 768, temperature: .35, tool_choice: "none"
      });
      return new Response(answerStream(upstream), {
        headers: { ...baseHeaders, "Content-Type": "application/x-ndjson; charset=utf-8" }
      });
    } catch {
      return json({ error: "Cloud model unavailable. Try again later." }, 503);
    }
  }
};
