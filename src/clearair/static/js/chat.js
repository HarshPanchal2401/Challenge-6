// Ask ClearAir chatbot. Sends the conversation (and the saved profile, if any) to our own server,
// which adds the live air data and streams back a plain-text reply. Replies are inserted with
// textContent, never as HTML. The conversation is kept for this browser tab only (sessionStorage).
(() => {
  "use strict";

  const root = document.querySelector("[data-chat]");
  const form = document.querySelector("[data-chat-form]");
  if (!root || !form) return;
  const log = root.querySelector("[data-chat-log]");
  const input = form.querySelector("textarea[name=q]");
  const sendBtn = form.querySelector("button[type=submit]");
  const starters = root.querySelector("[data-starters]");
  const userTpl = document.querySelector("template[data-user-bubble]");
  const botTpl = document.querySelector("template[data-bot-bubble]");
  const KEY = "clearair-chat";
  const MAX_SENT = 12;
  let history = [];
  let busy = false;

  const store = {
    load() {
      try {
        const v = JSON.parse(sessionStorage.getItem(KEY) || "[]");
        return Array.isArray(v) ? v : [];
      } catch {
        return [];
      }
    },
    save() {
      try {
        sessionStorage.setItem(KEY, JSON.stringify(history.slice(-40)));
      } catch {
        /* storage unavailable: the chat still works for this page */
      }
    },
  };

  function userBubble(text) {
    const el = userTpl.content.firstElementChild.cloneNode(true);
    el.textContent = text;
    log.append(el);
  }

  function botBubble(text) {
    const el = botTpl.content.firstElementChild.cloneNode(true);
    const p = el.querySelector("[data-text]");
    if (text !== undefined) p.textContent = text;
    log.append(el);
    return p;
  }

  function scroll(el) {
    el.scrollIntoView({ block: "nearest" });
  }

  function setBusy(on) {
    busy = on;
    sendBtn.disabled = on;
    log.setAttribute("aria-busy", String(on));
  }

  async function ask(question) {
    question = question.trim();
    if (busy || question.length < 2) return;
    setBusy(true);
    input.value = "";
    resize();
    starters.hidden = true;
    userBubble(question);
    history.push({ role: "user", content: question });
    const out = botBubble();
    scroll(out);
    let reply = "";
    try {
      const res = await fetch("/fragments/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          profile: window.ClearAir?.profile.load() || {},
          messages: history.slice(-MAX_SENT),
        }),
      });
      if (!res.ok || !res.body) {
        out.textContent = (await res.text()) || root.dataset.error;
        history.pop(); // let the user ask again
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        reply += decoder.decode(value, { stream: true });
        out.textContent = reply;
        scroll(out);
      }
      reply += decoder.decode();
      out.textContent = reply.trim() || root.dataset.error;
      if (reply.trim()) history.push({ role: "assistant", content: reply.trim().slice(0, 2000) });
      else history.pop();
    } catch {
      out.textContent = root.dataset.error;
      history.pop();
    } finally {
      store.save();
      setBusy(false);
      input.focus();
    }
  }

  function resize() {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
  }

  // Restore this tab's conversation after a reload.
  history = store
    .load()
    .filter((m) => m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string");
  for (const m of history) (m.role === "user" ? userBubble : botBubble)(m.content);
  if (history.length) starters.hidden = true;

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    ask(input.value);
  });
  input.addEventListener("input", resize);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      ask(input.value);
    }
  });
  document.querySelectorAll("[data-starter]").forEach((b) =>
    b.addEventListener("click", () => ask(b.dataset.starter)),
  );
  document.querySelector("[data-new-chat]")?.addEventListener("click", () => {
    if (busy) return;
    history = [];
    store.save();
    log.querySelectorAll(":scope > :not(:first-child)").forEach((n) => n.remove());
    starters.hidden = false;
    input.focus();
  });
})();
