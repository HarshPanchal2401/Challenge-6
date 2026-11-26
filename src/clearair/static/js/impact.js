// My impact: the log of "I did this" ticks lives in this browser; the server only adds up the
// numbers (from its impact engine) and renders the week.
(() => {
  "use strict";

  const box = document.querySelector("[data-impact]");
  if (!box) return;
  const errorBox = document.querySelector("[data-error]");
  const store = window.ClearAir.log;

  async function load() {
    box.setAttribute("aria-busy", "true");
    errorBox.classList.add("hidden");
    try {
      const res = await fetch("/fragments/impact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          profile: window.ClearAir.profile.load() || {},
          log: store.all(),
          labels: window.ClearAir.actions?.labels() || {},
          today: store.today(),
        }),
      });
      box.innerHTML = await res.text(); // server-rendered, auto-escaped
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
