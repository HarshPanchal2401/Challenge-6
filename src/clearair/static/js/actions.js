// Shared behaviour for server-rendered fragments: "I did this" toggles (saved in this browser's
// impact log), tabs, and the "what if" days stepper. Call ClearAir.actions.bind(root) after
// inserting a fragment.
(() => {
  "use strict";

  const LABELS = "clearair-log-labels";
  const readLabels = () => {
    try {
      return JSON.parse(localStorage.getItem(LABELS)) || {};
    } catch {
      return {};
    }
  };
  const saveLabel = (id, label) => {
    if (!label) return;
    try {
      const all = readLabels();
      all[id] = label.slice(0, 120);
      localStorage.setItem(LABELS, JSON.stringify(all));
    } catch {
      /* labels are a nicety; the log itself still works */
    }
  };

  function paint(btn, on) {
    btn.setAttribute("aria-pressed", String(on));
    btn.querySelector("[data-on]")?.toggleAttribute("hidden", !on);
    btn.querySelector("[data-off]")?.toggleAttribute("hidden", on);
  }

  function bindLogs(root) {
    const log = window.ClearAir?.log;
    if (!log) return;
    const done = new Set(log.doneOn(log.today()));
    root.querySelectorAll("[data-log]").forEach((btn) => {
      paint(btn, done.has(btn.dataset.log));
      btn.addEventListener("click", () => {
        log.toggle(btn.dataset.log, log.today());
        saveLabel(btn.dataset.log, btn.dataset.label);
        const on = log.doneOn(log.today()).includes(btn.dataset.log);
        paint(btn, on);
        document.dispatchEvent(new CustomEvent("clearair:logged"));
      });
    });
  }

  function bindTabs(root) {
    root.querySelectorAll("[data-tabs]").forEach((group) => {
      const tabs = [...group.querySelectorAll("[data-tab]")];
      tabs.forEach((tab) =>
        tab.addEventListener("click", () => {
          tabs.forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
          group.querySelectorAll("[data-panel]").forEach((p) => {
            p.hidden = p.dataset.panel !== tab.dataset.tab;
          });
        }),
      );
    });
  }

  function bindWhatIf(root) {
    const box = root.querySelector("[data-whatif]");
    if (!box) return;
    const WEEKS = 4.3;
    const low = Number(box.dataset.low);
    const high = Number(box.dataset.high);
    const km = Number(box.dataset.km);
    const daysEl = box.querySelector("[data-days]");
    let days = Number(daysEl.textContent) || 3;
    const out = (k) => box.querySelector(`[data-out="${k}"]`);
    const render = () => {
      daysEl.textContent = String(days);
      const lo = Math.round(days * WEEKS * low);
      const hi = Math.round(days * WEEKS * high);
      out("co2").textContent = lo === hi ? String(lo) : box.dataset.range.replace("{low}", lo).replace("{high}", hi);
      out("km").textContent = String(Math.round(days * WEEKS * km));
      out("trips").textContent = String(Math.round(days * 2 * WEEKS));
    };
    box.querySelector("[data-days-less]").addEventListener("click", () => {
      days = Math.max(0, days - 1);
      render();
    });
    box.querySelector("[data-days-more]").addEventListener("click", () => {
      days = Math.min(7, days + 1);
      render();
    });
    render();
  }

  // A short confetti burst for finished goals (skipped when the user prefers less motion).
  function celebrate() {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const colors = ["#2457c5", "#3daa63", "#f2c230", "#f08c3a", "#b23a7a", "#7ea6f2"];
    for (let i = 0; i < 70; i++) {
      const bit = document.createElement("span");
      bit.className = "confetti-bit";
      bit.style.left = `${Math.random() * 100}vw`;
      bit.style.background = colors[i % colors.length];
      bit.style.setProperty("--dx", `${(Math.random() - 0.5) * 240}px`);
      bit.style.setProperty("--rot", `${Math.random() * 720}deg`);
      bit.style.animationDelay = `${Math.random() * 0.4}s`;
      document.body.append(bit);
      setTimeout(() => bit.remove(), 2400);
    }
  }

  // Home air: steps done -> progress bar and "your air now" estimate.
  function bindHomePlan(root) {
    const plan = root.querySelector("[data-home-plan]");
    if (!plan) return;
    const update = (fromClick) => {
      const steps = [...plan.querySelectorAll("[data-step-row]")];
      const done = steps.filter((s) => s.querySelector('[data-log][aria-pressed="true"]'));
      plan.querySelector("[data-progress-fill]").style.width = `${(done.length / steps.length) * 100}%`;
      plan.querySelector("[data-progress-text]").textContent = plan.dataset.template
        .replace("{done}", done.length)
        .replace("{total}", steps.length);
      const values = done.map((s) => s.dataset.aqi).filter(Boolean).map(Number);
      const now = plan.querySelector("[data-air-now]");
      if (values.length) {
        const best = done.filter((s) => s.dataset.aqi).reduce((a, b) => (Number(b.dataset.aqi) < Number(a.dataset.aqi) ? b : a));
        now.textContent = best.dataset.aqi;
        now.closest("[data-air-now-box]").className = `lvl lvl-${best.dataset.level} flex flex-col rounded-2xl px-4 py-3`;
      }
      const all = done.length === steps.length;
      plan.querySelector("[data-home-done]").hidden = !all;
      if (all && fromClick) celebrate();
    };
    plan.addEventListener("click", (e) => {
      if (e.target.closest("[data-log]")) setTimeout(() => update(true), 0);
    });
    update(false);
  }

  window.ClearAir = Object.assign(window.ClearAir || {}, {
    celebrate,
    actions: {
      labels: readLabels,
      bind(root) {
        bindLogs(root);
        bindTabs(root);
        bindWhatIf(root);
        bindHomePlan(root);
      },
    },
  });
})();
