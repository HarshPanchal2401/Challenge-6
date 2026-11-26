// My family & settings: everything optional, merged into any saved profile, kept on this device.
(() => {
  "use strict";

  const form = document.querySelector("[data-family]");
  const store = window.ClearAir.profile;
  if (form) familyForm();

  function familyForm() {
  const MOTOR = ["two_wheeler", "auto_rickshaw", "car_petrol", "car_diesel", "car_cng", "car_ev", "bus", "metro"];
  const DEFAULT_KM = 10;
  const saved = document.querySelector("[data-saved]");
  const p = structuredClone(store.load() || { version: 1 });
  p.household = { adults: 2, children: 0, elderly: 0, conditions: [], ...p.household };
  p.home = { heatingFuel: "none", hasPurifier: false, ...p.home };
  p.lifestyle = { commuteMode: "none", commuteKmOneWay: 0, commuteDaysPerWeek: 5, ...p.lifestyle };

  const dirty = () => {
    if (saved) saved.hidden = true;
  };

  // Steppers: adults, children, older adults.
  const counts = () =>
    form.querySelectorAll("[data-count]").forEach((o) => (o.textContent = String(p.household[o.dataset.count] || 0)));
  form.querySelectorAll("[data-step]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const key = btn.dataset.step;
      const min = key === "adults" ? 1 : 0;
      p.household[key] = Math.min(20, Math.max(min, (p.household[key] || 0) + Number(btn.dataset.delta)));
      counts();
      dirty();
    }),
  );

  // Choice chips (single or multi).
  const get = {
    conditions: () => p.household.conditions,
    heating: () => p.home.heatingFuel,
    purifier: () => (p.home.hasPurifier ? "yes" : "no"),
    commute: () => p.lifestyle.commuteMode,
  };
  const set = {
    conditions: (v) => {
      const s = new Set(p.household.conditions);
      s.has(v) ? s.delete(v) : s.add(v);
      p.household.conditions = [...s];
    },
    heating: (v) => (p.home.heatingFuel = v),
    purifier: (v) => (p.home.hasPurifier = v === "yes"),
    commute: (v) => {
      p.lifestyle.commuteMode = v;
      if (v === "none") p.lifestyle.commuteKmOneWay = 0;
      else if (MOTOR.includes(v) && !p.lifestyle.commuteKmOneWay) p.lifestyle.commuteKmOneWay = DEFAULT_KM;
      fields();
    },
  };
  const paint = () =>
    form.querySelectorAll("[data-choices]").forEach((group) => {
      const cur = get[group.dataset.choices]();
      group.querySelectorAll("[data-value]").forEach((b) => {
        const on = Array.isArray(cur) ? cur.includes(b.dataset.value) : cur === b.dataset.value;
        b.setAttribute("aria-pressed", String(on));
      });
    });
  form.querySelectorAll("[data-choices] [data-value]").forEach((b) =>
    b.addEventListener("click", () => {
      set[b.closest("[data-choices]").dataset.choices](b.dataset.value);
      paint();
      dirty();
    }),
  );

  // Distance and days.
  const km = form.querySelector("#km");
  const days = form.querySelector("#days");
  const fields = () => {
    km.value = String(p.lifestyle.commuteKmOneWay || 0);
    days.value = String(p.lifestyle.commuteDaysPerWeek ?? 5);
  };
  km.addEventListener("input", () => {
    p.lifestyle.commuteKmOneWay = Math.min(200, Math.max(0, Number(km.value) || 0));
    dirty();
  });
  days.addEventListener("input", () => {
    p.lifestyle.commuteDaysPerWeek = Math.min(7, Math.max(0, Math.round(Number(days.value) || 0)));
    dirty();
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (store.save(p)) {
      if (saved) saved.hidden = false;
      window.ClearAir.celebrate?.();
      if (location.pathname === "/onboarding") location.href = "/dashboard";
    } else {
      form.querySelector("[data-save-error]").classList.remove("hidden");
    }
  });

  counts();
  paint();
  fields();
  }

  // Theme.
  const themes = document.querySelector("[data-theme-choices]");
  const paintTheme = () =>
    themes?.querySelectorAll("[data-value]").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.value === window.ClearAir.theme?.get())),
    );
  themes?.querySelectorAll("[data-value]").forEach((b) =>
    b.addEventListener("click", () => {
      window.ClearAir.theme?.set(b.dataset.value);
      paintTheme();
    }),
  );

  // Clear everything: profile, impact log, chat, location cookie.
  const clearBtn = document.querySelector("[data-clear]");
  clearBtn?.addEventListener("click", async () => {
    if (!window.confirm(clearBtn.dataset.confirm)) return;
    store.clear();
    window.ClearAir.log.clear();
    try {
      localStorage.removeItem("clearair-log-labels");
      sessionStorage.removeItem("clearair-chat");
    } catch {
      /* nothing to clear */
    }
    try {
      await fetch("/settings/clear", { method: "POST" });
    } catch {
      /* the local data is already gone */
    }
    document.querySelector("[data-cleared]").hidden = false;
  });

  paintTheme();
})();
