// Ask ClearAir chatbot (floating dock on every page, and the full /chat page).
// Sends conversation + saved profile; renders plain-text stream with textContent and clickable verified citations.
(() => {
  "use strict";

  const KEY = "clearair-chat";
  const MAX_SENT = 12;
  const USER_CLS = "max-w-[85%] self-end whitespace-pre-line rounded-[16px_16px_6px_16px] bg-primary px-3.5 py-3 text-[15px] leading-normal text-primary-foreground";
  const BOT_CLS = "max-w-[88%] self-start rounded-[16px_16px_16px_6px] bg-background px-3.5 py-3 text-[15px] leading-normal";

  function appendInline(parent, text) {
    const parts = String(text).split(/(\*\*[^*]+\*\*)/g);
    for (const part of parts) {
      if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
        const strong = document.createElement("strong");
        strong.textContent = part.slice(2, -2);
        parent.append(strong);
      } else if (part) {
        parent.append(document.createTextNode(part));
      }
    }
  }

  function renderFormatted(container, text, streaming = false) {
    const lines = String(text || "").split(/\r?\n/);
    const nodes = [];
    let list = null;
    let listTag = null;
    const flushList = () => {
      if (list) nodes.push(list);
      list = null;
      listTag = null;
    };
    for (const raw of lines) {
      const line = raw.trim();
      if (!line) {
        flushList();
        continue;
      }
      const ul = line.match(/^[-•*]\s+(.+)$/);
      const ol = !ul && line.match(/^\d+[.)]\s+(.+)$/);
      if (ul || ol) {
        const tag = ul ? "ul" : "ol";
        if (listTag !== tag) {
          flushList();
          list = document.createElement(tag);
          list.className = tag === "ul" ? "chat-list" : "chat-olist";
          listTag = tag;
        }
        const li = document.createElement("li");
        appendInline(li, (ul || ol)[1]);
        list.append(li);
      } else {
        flushList();
        const p = document.createElement("p");
        p.className = "chat-p";
        appendInline(p, line);
        nodes.push(p);
      }
    }
    flushList();
    if (!nodes.length) {
      const p = document.createElement("p");
      p.textContent = text;
      nodes.push(p);
    }
    if (streaming) {
      const cur = document.createElement("span");
      cur.setAttribute("data-streaming", "true");
      nodes[nodes.length - 1].append(cur);
    }
    container.replaceChildren(...nodes);
  }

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

  function appendCitations(el, citations, stale) {
    const items = Array.isArray(citations)
      ? citations.filter((c) => c && c.url && String(c.url).startsWith("https://"))
      : [];
    if (!items.length && !stale) return;
    const meta = document.createElement("div");
    meta.className = "mt-2 flex flex-wrap gap-1.5 border-t border-border pt-2 text-[11px] text-muted-foreground";
    if (stale) {
      const badge = document.createElement("span");
      badge.className = "rounded bg-muted px-1.5 py-0.5 font-semibold";
      badge.textContent = "Cached forecast";
      meta.append(badge);
    }
    items.forEach((c) => {
      const a = document.createElement("a");
      a.href = c.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "rounded bg-primary-soft px-2 py-0.5 font-medium text-primary-ink underline underline-offset-2";
      a.textContent = c.ref ? `[${c.ref}] ${c.publisher || c.title}` : (c.publisher || c.title);
      meta.append(a);
    });
    el.append(meta);
  }

  function compressImage(file) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        URL.revokeObjectURL(url);
        const maxDim = 1024;
        let { width, height } = img;
        if (width > maxDim || height > maxDim) {
          const scale = maxDim / Math.max(width, height);
          width = Math.round(width * scale);
          height = Math.round(height * scale);
        }
        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, width, height);
        resolve(canvas.toDataURL("image/jpeg", 0.82));
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error("bad image"));
      };
      img.src = url;
    });
  }

  function setup(root) {
    const log = root.querySelector("[data-chat-log]");
    const form = root.querySelector("[data-chat-form]");
    const input = form.querySelector("textarea");
    const sendBtn = form.querySelector("button[type=submit]");
    const starters = root.querySelector("[data-starters]");
    const fileInput = root.querySelector("[data-chat-file]");
    const attachBtn = root.querySelector("[data-chat-attach]");
    const previewBox = root.querySelector("[data-chat-preview]");
    const previewImg = root.querySelector("[data-preview-img]");
    const previewName = root.querySelector("[data-preview-name]");
    const previewClear = root.querySelector("[data-preview-clear]");
    let pendingImage = null;
    let busy = false;

    function clearImage() {
      pendingImage = null;
      if (fileInput) fileInput.value = "";
      if (previewImg) previewImg.removeAttribute("src");
      if (previewBox) {
        previewBox.classList.add("hidden");
        previewBox.classList.remove("flex");
      }
    }

    async function attachFile(file) {
      if (!file || !file.type.startsWith("image/")) return;
      try {
        pendingImage = await compressImage(file);
        if (previewImg) previewImg.src = pendingImage;
        if (previewName) previewName.textContent = file.name || "Photo attached";
        if (previewBox) {
          previewBox.classList.remove("hidden");
          previewBox.classList.add("flex");
        }
        input.focus();
      } catch {
        clearImage();
      }
    }

    attachBtn?.addEventListener("click", () => fileInput?.click());
    fileInput?.addEventListener("change", () => attachFile(fileInput.files?.[0]));
    previewClear?.addEventListener("click", clearImage);
    input.addEventListener("paste", (e) => {
      const item = [...(e.clipboardData?.items || [])].find((it) => it.type.startsWith("image/"));
      if (item) attachFile(item.getAsFile());
    });

    function bubble(role, text, citations = [], stale = false, imageUrl = null) {
      const el = document.createElement("div");
      el.className = role === "user" ? USER_CLS : BOT_CLS;
      if (role === "assistant") {
        const body = document.createElement("div");
        body.className = "chat-bot-body";
        body.dataset.text = "";
        renderFormatted(body, text, false);
        el.append(body);
        appendCitations(el, citations, stale);
      } else {
        if (imageUrl) {
          const thumb = document.createElement("img");
          thumb.src = imageUrl;
          thumb.alt = "";
          thumb.className = "chat-thumb mb-2 max-h-40 rounded-xl";
          el.append(thumb);
        }
        if (text) {
          const p = document.createElement("span");
          p.textContent = text;
          el.append(p);
        }
      }
      log.append(el);
      return el;
    }

    function syncStarters(hasHistory) {
      if (!starters) return;
      starters.hidden = false;
      starters.classList.toggle("is-compact", hasHistory);
    }

    function render() {
      log.querySelectorAll(":scope > :not(:first-child)").forEach((n) => n.remove());
      const history = store.load();
      for (const m of history) bubble(m.role, m.content, m.citations || [], Boolean(m.stale));
      syncStarters(history.length > 0);
      log.scrollTop = log.scrollHeight;
    }

    function resize() {
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
    }

    async function ask(question) {
      question = question.trim();
      const imgToSend = pendingImage;
      if (busy || (!imgToSend && question.length < 2)) return;
      const effectiveQuestion = question || "Is this suitable for the current AQI?";
      busy = true;
      sendBtn.disabled = true;
      log.setAttribute("aria-busy", "true");
      input.value = "";
      resize();
      clearImage();
      syncStarters(true);
      const history = store.load();
      const storedText = imgToSend ? `[Photo] ${effectiveQuestion}` : effectiveQuestion;
      history.push({ role: "user", content: storedText });
      bubble("user", effectiveQuestion, [], false, imgToSend);
      const outWrap = bubble("assistant", "…");
      const out = outWrap.querySelector("[data-text]");
      log.scrollTop = log.scrollHeight;
      let reply = "";
      let citations = [];
      let stale = false;
      try {
        const payload = {
          profile: window.ClearAir?.profile.load() || {},
          messages: history.slice(-MAX_SENT).map((m, idx, arr) => ({
            role: m.role,
            content: idx === arr.length - 1 ? effectiveQuestion : m.content,
          })),
        };
        if (imgToSend) payload.imageDataUrl = imgToSend;
        const res = await fetch("/fragments/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        try {
          citations = JSON.parse(res.headers.get("X-ClearAir-Citations") || "[]");
        } catch {
          citations = [];
        }
        stale = res.headers.get("X-ClearAir-Stale") === "true";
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
          renderFormatted(out, reply, true);
          log.scrollTop = log.scrollHeight;
        }
        reply = (reply + decoder.decode()).trim();
        renderFormatted(out, reply || root.dataset.error, false);
        if (reply) {
          const usedCitations = (Array.isArray(citations) ? citations : [])
            .map((c, idx) => ({ ...c, ref: idx + 1 }))
            .filter((c) => reply.includes(`[${c.ref}]`));
          appendCitations(outWrap, usedCitations, stale);
          history.push({ role: "assistant", content: reply.slice(0, 2000), citations: usedCitations, stale });
          store.save(history);
        }
      } catch {
        renderFormatted(out, root.dataset.error, false);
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
