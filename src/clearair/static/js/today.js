// Today: loads "3 things to do today" + checklist, keeps counts current, and shows Smart AQI alerts.
(() => {
  "use strict";

  const box = document.querySelector("[data-today-actions]");
  const count = document.querySelector("[data-done-count]");
  const nudge = document.querySelector("[data-need-profile]");
  const ring = document.querySelector("[data-todo-ring]");
  const progress = document.querySelector("[data-progress]");
  const error = document.querySelector("[data-today-error]");
  const allDone = document.querySelector("[data-all-done]");
  let wasDone = null;

  function updateCount() {
    if (!box) return;
    const all = box.querySelectorAll("[data-checklist] [data-log]");
    const done = box.querySelectorAll('[data-checklist] [data-log][aria-pressed="true"]').length;
    if (progress) progress.hidden = !all.length;
    if (!all.length) return;
    if (count) count.textContent = count.dataset.template.replace("{done}", done).replace("{total}", all.length);
    if (ring) {
      ring.style.setProperty("--p", String((done / all.length) * 100));
      ring.querySelector("[data-ring-text]").textContent = `${done}/${all.length}`;
    }
    const finished = done === all.length;
    allDone?.classList.toggle("hidden", !finished);
    allDone?.classList.toggle("flex", finished);
    if (finished && wasDone === false) window.ClearAir?.notify?.(allDone?.textContent?.trim() || "Done");
    wasDone = finished;
  }

  function renderAlerts() {
    const alertBox = document.querySelector("[data-smart-alerts]");
    if (!alertBox) return;
    const saved = window.ClearAir?.profile?.load() || {};
    if (saved.notificationsEnabled === false) return;
    const threshold = Number(saved.alertAqiThreshold || 151);
    const aqi = Number(alertBox.dataset.aqi || 0);
    const level = Number(alertBox.dataset.level || 0);
    const alerts = [];

    if (aqi >= threshold) {
      alerts.push({ key: "high", text: alertBox.dataset.msgHigh, urgent: true });
    }
    try {
      const series = JSON.parse(alertBox.dataset.chart || "[]").filter((v) => typeof v === "number");
      if (series.length >= 4 && series[0] > 0 && Math.max(...series.slice(1)) > series[0] * 1.35) {
        alerts.push({ key: "spike", text: alertBox.dataset.msgSpike, urgent: false });
      }
    } catch {
      /* ignore */
    }
    const h = saved.household || {};
    if (level >= 2 && (h.children > 0 || h.elderly > 0 || (h.conditions || []).length > 0)) {
      alerts.push({ key: "sensitive", text: alertBox.dataset.msgSensitive, urgent: true });
    }
    if (alertBox.dataset.best && level >= 2) {
      alerts.push({ key: "clean", text: alertBox.dataset.msgClean, urgent: false });
    }
    if (!alerts.length) return;

    alertBox.classList.remove("hidden");
    alertBox.classList.add("flex");
    alertBox.replaceChildren(
      ...alerts.map((a) => {
        const div = document.createElement("div");
        div.setAttribute("role", "status");
        div.className = a.urgent
          ? "rounded-2xl border border-danger-border bg-danger-muted px-4 py-3 text-sm font-semibold text-danger"
          : "rounded-2xl border border-border bg-primary-soft px-4 py-3 text-sm font-medium text-primary-ink";
        div.textContent = a.text;
        return div;
      }),
    );

    if (
      saved.notificationsEnabled &&
      "Notification" in window &&
      Notification.permission === "granted"
    ) {
      const top = alerts.find((a) => a.urgent) || alerts[0];
      const dedupKey = `aqi:${top.key}:${alertBox.dataset.place}`;
      if (!window.ClearAir?.alerts?.wasSentToday(dedupKey)) {
        try {
          new Notification("ClearAir", { body: top.text });
          window.ClearAir?.alerts?.markSentToday(dedupKey);
        } catch {
          /* browser blocked background notification */
        }
      }
    }
  }

  async function load() {
    if (!box) return;
    box.setAttribute("aria-busy", "true");
    const saved = window.ClearAir?.profile.load();
    if (nudge) nudge.hidden = Boolean(saved);
    const fc = window.ClearAir?.fragCache;
    const cacheKey = fc ? fc.key("today", "action-dialog") : null;
    const cached = cacheKey ? fc.get(cacheKey) : null;
    if (cached) {
      box.innerHTML = cached;
      box.setAttribute("aria-busy", "false");
      window.ClearAir?.actions?.bind(box);
      updateCount();
      return;
    }
    try {
      const res = await fetch("/fragments/today", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: saved || {}, day: "today" }),
      });
      if (!res.ok) throw new Error("Could not load priorities");
      const html = await res.text();
      box.innerHTML = html;
      if (cacheKey) fc.set(cacheKey, html);
      window.ClearAir?.actions?.bind(box);
      updateCount();
    } catch {
      if (error) box.replaceChildren(error.content.cloneNode(true));
    } finally {
      box.setAttribute("aria-busy", "false");
    }
  }

  function syncHeroScale() {
    const hero = document.querySelector("[data-hero-gauge]");
    if (!hero) return;
    const scale = window.ClearAir?.profile?.load()?.aqiScale || "us";
    const raw = hero.dataset[scale];
    if (!raw) return;
    try {
      const data = JSON.parse(raw);
      const valEl = hero.querySelector("[data-gauge-value]");
      const lblEl = hero.querySelector("[data-gauge-label]");
      const fig = hero.querySelector("figure");
      if (valEl && data.val) valEl.textContent = data.val;
      if (lblEl && data.label) lblEl.textContent = data.label;
      if (fig && data.label && data.val) fig.setAttribute("aria-label", `${data.label}: ${data.val}`);
    } catch {
      /* keep server default */
    }
  }

  box?.addEventListener("click", (event) => {
    const detailButton = event.target.closest("[data-open-action-details]");
    if (detailButton) {
      detailButton.closest("[data-checklist-item]").querySelector("dialog").showModal();
      return;
    }
    const retry = event.target.closest("[data-retry-today]");
    if (!retry) return;
    retry.disabled = true;
    load();
  });
  document.addEventListener("clearair:logged", updateCount);
  syncHeroScale();
  renderAlerts();
  load();
})();
