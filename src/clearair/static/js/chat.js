// Ask ClearAir: sends the question (and the saved profile, if any) to our server and appends the
// server-rendered answer. The conversation is kept only in this page; nothing is stored.
(() => {
  "use strict";

  const form = document.querySelector("[data-chat-form]");
  if (!form) return;
  const log = document.querySelector("[data-chat-log]");
  const input = form.querySelector("input[name=q]");
  const thinking = document.querySelector("template[data-thinking]");
  let busy = false;

  function bubble(text) {
    const el = document.createElement("div");
    el.className = "ms-auto max-w-[85%] rounded-2xl bg-primary px-4 py-2 text-primary-foreground";
    el.textContent = text; // user text is never parsed as HTML
    return el;
  }

  async function ask(question) {
    question = question.trim();
    if (busy || question.length < 2) return;
    busy = true;
    input.value = "";
    log.append(bubble(question));
    const slot = document.createElement("div");
    slot.append(thinking.content.cloneNode(true));
    log.append(slot);
    slot.scrollIntoView({ block: "nearest" });
    try {
      const res = await fetch("/fragments/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: window.ClearAir?.profile.load() || {}, question }),
      });
      slot.innerHTML = await res.text(); // server-rendered, auto-escaped
    } catch {
      slot.textContent = form.dataset.error || "Something went wrong. Please try again.";
    } finally {
      busy = false;
      slot.scrollIntoView({ block: "nearest" });
    }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    ask(input.value);
  });
  document.querySelectorAll("[data-starter]").forEach((b) =>
    b.addEventListener("click", () => ask(b.dataset.starter)),
  );
})();
