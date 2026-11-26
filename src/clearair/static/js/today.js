// Today: loads "3 things to do today" (from the plan) and keeps the "N of 3 done" count current.
(() => {
  "use strict";

  const box = document.querySelector("[data-today-actions]");
  if (!box) return;
  const count = document.querySelector("[data-done-count]");
  const nudge = document.querySelector("[data-need-profile]");

  function updateCount() {
    const all = box.querySelectorAll("[data-log]");
    const done = box.querySelectorAll('[data-log][aria-pressed="true"]').length;
    if (count && all.length) {
      count.textContent = count.dataset.template.replace("{done}", done).replace("{total}", all.length);
    }
  }

  async function load() {
    const saved = window.ClearAir?.profile.load();
    if (!saved && nudge) nudge.classList.remove("hidden");
    try {
      const res = await fetch("/fragments/today", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: saved || {}, day: "today" }),
      });
      box.innerHTML = await res.text(); // server-rendered, auto-escaped
      window.ClearAir?.actions?.bind(box);
      updateCount();
    } catch {
      /* keep the loading text; the rest of the page still works */
    } finally {
      box.setAttribute("aria-busy", "false");
    }
  }

  document.addEventListener("clearair:logged", updateCount);
  load();
})();
