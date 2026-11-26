// My impact: the log of "I did this today" ticks lives in this browser; the server only adds up
// the numbers (from its impact engine) and renders the list.
(() => {
  "use strict";

  const box = document.querySelector("[data-impact]");
  if (!box) return;
  const errorBox = document.querySelector("[data-error]");
  const store = window.ClearAir.log;

  async function load() {
    const today = store.today();
    box.setAttribute("aria-busy", "true");
    errorBox.classList.add("hidden");
    try {
      const res = await fetch("/fragments/impact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          profile: window.ClearAir.profile.load() || {},
          counts: store.counts(),
          today: store.doneOn(today),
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
