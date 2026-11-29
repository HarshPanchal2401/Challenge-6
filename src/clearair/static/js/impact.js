// My impact: loads activity totals + weekly AI summary from local logs.
(() => {
  "use strict";

  const box = document.querySelector("[data-impact]");
  const weeklyBox = document.querySelector("[data-weekly-summary]");
  if (!box) return;
  const errorBox = document.querySelector("[data-error]");
  const store = window.ClearAir.log;

  function payload() {
    return JSON.stringify({
      profile: window.ClearAir.profile.load() || {},
      log: store.all(),
      labels: window.ClearAir.actions?.labels() || {},
      today: store.today(),
    });
  }

  async function loadWeekly() {
    if (!weeklyBox) return;
    const fc = window.ClearAir?.fragCache;
    const body = payload();
    const cacheKey = fc ? fc.key("weekly-summary", body) : null;
    const cached = cacheKey ? fc.get(cacheKey) : null;
    if (cached) {
      weeklyBox.innerHTML = cached;
      return;
    }
    try {
      const res = await fetch("/fragments/weekly-summary", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
      });
      if (res.ok) {
        const html = await res.text();
        weeklyBox.innerHTML = html;
        if (cacheKey) fc.set(cacheKey, html);
      }
    } catch {
      /* optional summary */
    }
  }

  async function load() {
    box.setAttribute("aria-busy", "true");
    errorBox.classList.add("hidden");
    try {
      const res = await fetch("/fragments/impact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: payload(),
      });
      box.innerHTML = await res.text();
      loadWeekly();
    } catch {
      errorBox.classList.remove("hidden");
    } finally {
      box.setAttribute("aria-busy", "false");
    }
  }

  box.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-log]");
    if (!btn) return;
    store.toggle(btn.dataset.log, store.today());
    load();
  });
  document.querySelector("[data-retry]")?.addEventListener("click", load);
  load();
})();
