const $ = selector => document.querySelector(selector);
const login = $("#login"), chat = $("#chat"), actions = $("#actions");
const transcript = $("#transcript"), message = $("#message"), send = $("#send");
const signIn = $("#sign-in"), code = $("#code");
let history = [], busy = false;

async function api(path, body) {
  return fetch("/api/" + path, body === undefined ? { cache: "no-store" } : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), cache: "no-store"
  });
}
function showChat(signedIn) {
  chat.hidden = actions.hidden = !signedIn;
  login.hidden = signedIn;
  if (signedIn) message.focus();
}
function clearChat() {
  history = [];
  transcript.replaceChildren();
  const welcome = document.createElement("div");
  welcome.className = "welcome";
  const title = document.createElement("h2");
  title.textContent = "How can I help today?";
  const description = document.createElement("p");
  description.textContent = "Study, focus, or talk through what’s on your mind.";
  welcome.append(title, description);
  transcript.append(welcome);
  $("#chat-status").textContent = "Your text is processed in the cloud. AI can make mistakes.";
}
function bubble(text, fromUser = false) {
  transcript.querySelector(".welcome")?.remove();
  const element = document.createElement("div");
  element.className = fromUser ? "message user" : "message";
  element.textContent = text;
  transcript.append(element);
  transcript.scrollTop = transcript.scrollHeight;
  return element;
}
function boundedHistory() {
  let remaining = 6000;
  const selected = [];
  for (const turn of history.slice(-6).reverse()) {
    remaining -= turn[0].length + turn[1].length;
    if (remaining < 0) break;
    selected.unshift(turn);
  }
  return selected;
}
$("#login-form").addEventListener("submit", async event => {
  event.preventDefault();
  signIn.disabled = true;
  $("#login-status").textContent = "Signing in…";
  try {
    const response = await api("login", { code: code.value });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Could not sign in.");
    code.value = "";
    $("#login-status").textContent = "";
    showChat(true);
  } catch (error) {
    $("#login-status").textContent = error.message || "Cloud service unavailable.";
  } finally { signIn.disabled = false; }
});
$("#logout").addEventListener("click", async () => {
  if (busy) return;
  try {
    const response = await api("logout", {});
    if (!response.ok) throw new Error();
    clearChat();
    showChat(false);
  } catch {
    $("#chat-status").textContent = "Could not sign out. Try again.";
  }
});
$("#clear").addEventListener("click", () => { if (!busy) clearChat(); });
$("#composer").addEventListener("submit", async event => {
  event.preventDefault();
  const prompt = message.value.trim();
  if (busy || !prompt) return;
  busy = true;
  send.disabled = $("#clear").disabled = $("#logout").disabled = true;
  message.value = "";
  bubble(prompt, true);
  const reply = bubble("Preparing reply…");
  $("#chat-status").textContent = "Healer is preparing your response.";
  try {
    const response = await api("chat", { prompt, history: boundedHistory() });
    if (response.status === 401) {
      reply.textContent = "Your session expired. Sign in again to continue.";
      clearChat(); showChat(false); return;
    }
    if (!response.ok) {
      const result = await response.json();
      throw new Error(result.error || "Cloud model unavailable.");
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "", complete = false;
    try {
      while (!complete) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buffer += decoder.decode(chunk.value, { stream: true });
        let newline;
        while ((newline = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, newline);
          buffer = buffer.slice(newline + 1);
          if (!line.trim()) continue;
          const part = JSON.parse(line);
          if (part.error) throw new Error("Healer couldn't finish. Try again.");
          reply.textContent = part.text;
          transcript.scrollTop = transcript.scrollHeight;
          if (part.done) {
            history = [...history, [prompt, part.text]].slice(-6);
            complete = true;
            break;
          }
        }
      }
      if (!complete) throw new Error("The connection ended before the reply finished.");
    } finally { await reader.cancel().catch(() => {}); }
    $("#chat-status").textContent = "Your text is processed in the cloud. AI can make mistakes.";
  } catch (error) {
    reply.textContent = "Healer couldn't finish that reply.";
    message.value = prompt;
    $("#chat-status").textContent = error.message || "Try again.";
  } finally {
    busy = false;
    send.disabled = $("#clear").disabled = $("#logout").disabled = false;
    if (!chat.hidden) message.focus();
  }
});
api("status").then(response => {
  if (response.ok) showChat(true);
  else if (response.status === 503) $("#login-status").textContent = "The cloud service needs to be configured.";
}).catch(() => { $("#login-status").textContent = "The cloud service is unreachable."; });
