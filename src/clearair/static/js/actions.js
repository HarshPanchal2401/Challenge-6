// Shared behaviour for server-rendered fragments: "I did this" toggles, tabs, what-if calculator
// (CO2 + km + financial savings), skip/alternative actions, and recommendation feedback.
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
        if (on) {
          window.ClearAir?.feedback?.set(btn.dataset.log, "accepted");
          notify(btn.dataset.label || "Done");
        }
        document.dispatchEvent(new CustomEvent("clearair:logged"));
      });
    });
  }

  function bindFeedback(root) {
    const fb = window.ClearAir?.feedback;
    const saved = fb ? fb.all() : {};
    root.querySelectorAll("[data-feedback]").forEach((btn) => {
      const id = btn.dataset.feedbackId;
      const picked = saved[id] === btn.dataset.feedback;
      if (picked) {
        btn.classList.add("is-picked");
        btn.setAttribute("aria-pressed", "true");
      }
      btn.addEventListener("click", () => {
        const vote = btn.dataset.feedback;
        fb?.set(id, vote);
        root.querySelectorAll(`[data-feedback][data-feedback-id="${CSS.escape(id)}"]`).forEach((b) => {
          const on = b === btn;
          b.classList.toggle("is-picked", on);
          b.setAttribute("aria-pressed", String(on));
        });
      });
    });
    root.querySelectorAll("[data-skip]").forEach((btn) => {
      const id = btn.dataset.skip;
      if (saved[id] === "skipped") {
        btn.closest("[data-checklist-item]")?.classList.add("opacity-60");
      }
      btn.addEventListener("click", () => {
        fb?.set(id, "skipped");
        const card = btn.closest("[data-checklist-item]");
        card?.classList.add("opacity-60");
        const alt = card?.querySelector(`[data-alt-box="chk-${id}"]`);
        alt?.classList.remove("hidden");
      });
    });
    root.querySelectorAll("[data-show-alt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const box = root.querySelector(`[data-alt-box="${CSS.escape(btn.dataset.showAlt)}"]`);
        box?.classList.toggle("hidden");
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
    const mlow = Number(box.dataset.mlow || 0);
    const mhigh = Number(box.dataset.mhigh || 0);
    const currency = box.dataset.currency || "USD";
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
      const moneyEl = out("money");
      if (moneyEl) {
        const mlo = Math.round(days * WEEKS * mlow);
        const mhi = Math.round(days * WEEKS * mhigh);
        const txt = mlo === mhi ? String(mlo) : box.dataset.range.replace("{low}", mlo).replace("{high}", mhi);
        moneyEl.textContent = `${txt} ${currency}`;
      }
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

  let toastTimer = null;
  let toastEl = null;

  // Show a concise top-right notification toast for 2 seconds.
  function notify(message) {
    if (!message) return;
    if (toastTimer) clearTimeout(toastTimer);
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.className = "clearair-toast";
      toastEl.setAttribute("role", "status");
      toastEl.setAttribute("aria-live", "polite");
    }
    toastEl.textContent = String(message).trim();
    if (!toastEl.isConnected) document.body.append(toastEl);
    toastTimer = setTimeout(() => {
      toastEl?.remove();
      toastTimer = null;
    }, 2000);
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
      const doneBanner = plan.querySelector("[data-home-done]");
      doneBanner.hidden = !all;
      if (all && fromClick) notify(doneBanner.textContent?.trim() || "All steps done");
    };
    plan.addEventListener("click", (e) => {
      if (e.target.closest("[data-log]")) setTimeout(() => update(true), 0);
    });
    update(false);
  }

  window.ClearAir = Object.assign(window.ClearAir || {}, {
    notify,
    actions: {
      labels: readLabels,
      bind(root) {
        bindLogs(root);
        bindFeedback(root);
        bindTabs(root);
        bindWhatIf(root);
        bindHomePlan(root);
      },
    },
  });
})();
