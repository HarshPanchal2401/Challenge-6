// Ask ClearAir chatbot (floating dock on every page, and the full /chat page). Sends the
// conversation (and the saved profile, if any) to our own server, which adds the live air data
// and streams back plain text. Replies are inserted with textContent, never as HTML. The
// conversation is kept for this browser tab only (sessionStorage) and shared by dock and page.
(() => {
  "use strict";

  const KEY = "clearair-chat";
  const MAX_SENT = 12;
  const USER_CLS = "max-w-[85%] self-end whitespace-pre-line rounded-[16px_16px_6px_16px] bg-primary px-3.5 py-3 text-[15px] leading-normal text-primary-foreground";
  const BOT_CLS = "max-w-[85%] self-start whitespace-pre-line rounded-[16px_16px_16px_6px] bg-background px-3.5 py-3 text-[15px] leading-normal";

  const store = {
    load() {
      try {
        const v = JSON.parse(sessionStorage.getItem(KEY) || "[]");
        return Array.isArray(v)
          ? v.filter((m) => m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string")
          : [];
      } catch {
        return [];
      }
    },
    save(history) {
      try {
        sessionStorage.setItem(KEY, JSON.stringify(history.slice(-40)));
      } catch {
        /* storage unavailable: the chat still works on this page */
      }
    },
  };

  function setup(root) {
    const log = root.querySelector("[data-chat-log]");
    const form = root.querySelector("[data-chat-form]");
    const input = form.querySelector("textarea");
    const sendBtn = form.querySelector("button[type=submit]");
    const starters = root.querySelector("[data-starters]");
    let busy = false;

    function bubble(role, text) {
      const el = document.createElement("div");
      el.className = role === "user" ? USER_CLS : BOT_CLS;
      if (role === "assistant") el.dataset.text = "";
      el.textContent = text;
      log.append(el);
      return el;
    }

    function render() {
      log.querySelectorAll(":scope > :not(:first-child)").forEach((n) => n.remove());
      const history = store.load();
      for (const m of history) bubble(m.role, m.content);
      starters.hidden = history.length > 0;
      log.scrollTop = log.scrollHeight;
    }

    function resize() {
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
    }

    async function ask(question) {
      question = question.trim();
      if (busy || question.length < 2) return;
      busy = true;
      sendBtn.disabled = true;
      log.setAttribute("aria-busy", "true");
      input.value = "";
      resize();
      starters.hidden = true;
      const history = store.load();
      history.push({ role: "user", content: question });
      bubble("user", question);
      const out = bubble("assistant", "…");
      log.scrollTop = log.scrollHeight;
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
          return;
        }
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          reply += decoder.decode(value, { stream: true });
          out.textContent = reply;
          log.scrollTop = log.scrollHeight;
        }
        reply = (reply + decoder.decode()).trim();
        out.textContent = reply || root.dataset.error;
        if (reply) {
          history.push({ role: "assistant", content: reply.slice(0, 2000) });
          store.save(history);
        }
      } catch {
        out.textContent = root.dataset.error;
      } finally {
        busy = false;
        sendBtn.disabled = false;
        log.setAttribute("aria-busy", "false");
      }
    }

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
    root.querySelectorAll("[data-starter]").forEach((b) => b.addEventListener("click", () => ask(b.dataset.starter)));
    render();
    return { render, focus: () => input.focus() };
  }

  const boxes = [...document.querySelectorAll("[data-chat]")].map(setup);

  document.querySelectorAll("[data-new-chat]").forEach((btn) =>
    btn.addEventListener("click", () => {
      store.save([]);
      boxes.forEach((b) => b.render());
      boxes[0]?.focus();
    }),
  );

  // Floating dock: open / close, Esc to close, focus moves sensibly.
  const dock = document.querySelector("[data-chat-dock]");
  if (dock) {
    const openBtn = dock.querySelector("[data-dock-open]");
    const panel = dock.querySelector("[data-dock-panel]");
    const box = boxes[boxes.length - 1];
    const open = () => {
      panel.hidden = false;
      openBtn.hidden = true;
      openBtn.setAttribute("aria-expanded", "true");
      box.render();
      box.focus();
    };
    const close = () => {
      panel.hidden = true;
      openBtn.hidden = false;
      openBtn.setAttribute("aria-expanded", "false");
      openBtn.focus();
    };
    openBtn.addEventListener("click", open);
    dock.querySelector("[data-dock-close]").addEventListener("click", close);
    panel.addEventListener("keydown", (e) => {
      if (e.key === "Escape") close();
    });
    document.querySelectorAll("[data-open-chat]").forEach((el) => el.addEventListener("click", open));
  }
})();
