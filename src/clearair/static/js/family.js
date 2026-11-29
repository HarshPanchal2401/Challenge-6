// My family & settings: full lifestyle/home profile, member precaution cards, preferences, and full data wipe.
(() => {
  "use strict";

  const form = document.querySelector("[data-family]");
  const store = window.ClearAir.profile;
  if (form) familyForm();

  function familyForm() {
    const MOTOR = ["two_wheeler", "auto_rickshaw", "car_petrol", "car_diesel", "car_cng", "car_ev", "bus", "metro"];
    const DEFAULT_KM = 10;
    const savedLabel = form.dataset.savedLabel || document.querySelector("[data-saved]")?.textContent?.trim() || "Saved";
    const dirtyStatus = form.querySelector("[data-dirty-status]");
    const p = structuredClone(store.load() || { version: 1 });
    p.household = { adults: 2, children: 0, elderly: 0, conditions: [], ...p.household };
    p.home = {
      heatingFuel: "none",
      cookingFuel: "lpg",
      windowSealing: "average",
      ventilationHabit: "closed",
      hasPurifier: false,
      hasExhaustFan: false,
      ...p.home,
    };
    p.lifestyle = {
      commuteMode: "none",
      commuteKmOneWay: 0,
      commuteDaysPerWeek: 5,
      dayStart: "09:00",
      dayEnd: "17:00",
      sleepStart: "22:30",
      sleepEnd: "06:30",
      outdoorExercise: "none",
      exerciseTime: "morning",
      budget: "moderate",
      burnsWasteOrLeaves: false,
      ...p.lifestyle,
    };

    const dirty = () => {
      if (dirtyStatus) dirtyStatus.classList.add("font-semibold", "text-primary-ink");
      renderPrecautions();
    };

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

    const get = {
      conditions: () => p.household.conditions,
      heating: () => p.home.heatingFuel,
      cooking: () => p.home.cookingFuel,
      purifier: () => (p.home.hasPurifier ? "yes" : "no"),
      exhaust: () => (p.home.hasExhaustFan ? "yes" : "no"),
      commute: () => p.lifestyle.commuteMode,
    };
    const set = {
      conditions: (v) => {
        const s = new Set(p.household.conditions);
        s.has(v) ? s.delete(v) : s.add(v);
        p.household.conditions = [...s];
      },
      heating: (v) => (p.home.heatingFuel = v),
      cooking: (v) => (p.home.cookingFuel = v),
      purifier: (v) => (p.home.hasPurifier = v === "yes"),
      exhaust: (v) => (p.home.hasExhaustFan = v === "yes"),
      commute: (v) => {
        p.lifestyle.commuteMode = v;
        if (v === "none") p.lifestyle.commuteKmOneWay = 0;
        else if (MOTOR.includes(v) && !p.lifestyle.commuteKmOneWay) p.lifestyle.commuteKmOneWay = DEFAULT_KM;
        fields();
      },
    };
    const paint = () =>
      form.querySelectorAll("[data-choices]").forEach((group) => {
        const getter = get[group.dataset.choices];
        if (!getter) return;
        const cur = getter();
        group.querySelectorAll("[data-value]").forEach((b) => {
          const on = Array.isArray(cur) ? cur.includes(b.dataset.value) : cur === b.dataset.value;
          b.setAttribute("aria-pressed", String(on));
        });
      });
    form.querySelectorAll("[data-choices] [data-value]").forEach((b) =>
      b.addEventListener("click", () => {
        const key = b.closest("[data-choices]").dataset.choices;
        set[key]?.(b.dataset.value);
        paint();
        dirty();
      }),
    );

    const km = form.querySelector("#km");
    const days = form.querySelector("#days");
    const sealing = form.querySelector("#sealing");
    const ventilation = form.querySelector("#ventilation");
    const dayStart = form.querySelector("#day-start");
    const dayEnd = form.querySelector("#day-end");
    const sleepStart = form.querySelector("#sleep-start");
    const sleepEnd = form.querySelector("#sleep-end");
    const exFreq = form.querySelector("#exercise-freq");
    const exTime = form.querySelector("#exercise-time");
    const budget = form.querySelector("#budget");
    const burns = form.querySelector("#burns-waste");

    const fields = () => {
      km.value = String(p.lifestyle.commuteKmOneWay || 0);
      days.value = String(p.lifestyle.commuteDaysPerWeek ?? 5);
      if (sealing) sealing.value = p.home.windowSealing || "average";
      if (ventilation) ventilation.value = p.home.ventilationHabit || "closed";
      if (dayStart) dayStart.value = p.lifestyle.dayStart || "09:00";
      if (dayEnd) dayEnd.value = p.lifestyle.dayEnd || "17:00";
      if (sleepStart) sleepStart.value = p.lifestyle.sleepStart || "22:30";
      if (sleepEnd) sleepEnd.value = p.lifestyle.sleepEnd || "06:30";
      if (exFreq) exFreq.value = p.lifestyle.outdoorExercise || "none";
      if (exTime) exTime.value = p.lifestyle.exerciseTime || "morning";
      if (budget) budget.value = p.lifestyle.budget || "moderate";
      if (burns) burns.checked = Boolean(p.lifestyle.burnsWasteOrLeaves);
    };

    km.addEventListener("input", () => {
      p.lifestyle.commuteKmOneWay = Math.min(200, Math.max(0, Number(km.value) || 0));
      dirty();
    });
    days.addEventListener("input", () => {
      p.lifestyle.commuteDaysPerWeek = Math.min(7, Math.max(0, Math.round(Number(days.value) || 0)));
      dirty();
    });
    sealing?.addEventListener("change", () => { p.home.windowSealing = sealing.value; dirty(); });
    ventilation?.addEventListener("change", () => { p.home.ventilationHabit = ventilation.value; dirty(); });
    dayStart?.addEventListener("change", () => { p.lifestyle.dayStart = dayStart.value || "09:00"; dirty(); });
    dayEnd?.addEventListener("change", () => { p.lifestyle.dayEnd = dayEnd.value || "17:00"; dirty(); });
    sleepStart?.addEventListener("change", () => { p.lifestyle.sleepStart = sleepStart.value || "22:30"; dirty(); });
    sleepEnd?.addEventListener("change", () => { p.lifestyle.sleepEnd = sleepEnd.value || "06:30"; dirty(); });
    exFreq?.addEventListener("change", () => { p.lifestyle.outdoorExercise = exFreq.value; dirty(); });
    exTime?.addEventListener("change", () => { p.lifestyle.exerciseTime = exTime.value; dirty(); });
    budget?.addEventListener("change", () => { p.lifestyle.budget = budget.value; dirty(); });
    burns?.addEventListener("change", () => { p.lifestyle.burnsWasteOrLeaves = burns.checked; dirty(); });

    function renderPrecautions() {
      const list = document.querySelector("[data-member-precautions-list]");
      if (!list) return;
      const cards = [];
      if (p.household.children > 0) cards.push(list.dataset.msgChildren);
      if (p.household.elderly > 0) cards.push(list.dataset.msgElderly);
      const conds = new Set(p.household.conditions || []);
      if (conds.has("asthma") || conds.has("copd")) cards.push(list.dataset.msgLung);
      if (conds.has("heart_disease")) cards.push(list.dataset.msgHeart);
      if (conds.has("pregnancy")) cards.push(list.dataset.msgPregnancy);
      if (!cards.length) cards.push(list.dataset.msgAdults);
      list.replaceChildren(
        ...cards.map((txt) => {
          const el = document.createElement("div");
          el.className = "rounded-2xl bg-primary-soft p-3.5 text-sm text-primary-ink";
          el.textContent = txt;
          return el;
        }),
      );
    }

    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (store.save(p)) {
        window.ClearAir?.fragCache?.clear();
        if (dirtyStatus) dirtyStatus.classList.remove("font-semibold", "text-primary-ink");
        window.ClearAir?.notify?.(savedLabel);
        if (location.pathname === "/onboarding") location.href = "/dashboard";
      } else {
        form.querySelector("[data-save-error]").classList.remove("hidden");
      }
    });

    counts();
    paint();
    fields();
    renderPrecautions();
  }

  // Settings: Theme, AQI scale, Alerts, Language, Recommendation preference.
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

  const scales = document.querySelector("[data-scale-choices]");
  const paintScale = () => {
    const cur = store.load()?.aqiScale || "us";
    scales?.querySelectorAll("[data-value]").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.value === cur)),
    );
  };
  scales?.querySelectorAll("[data-value]").forEach((b) =>
    b.addEventListener("click", () => {
      const p = store.load() || { version: 1 };
      p.aqiScale = b.dataset.value;
      store.save(p);
      paintScale();
    }),
  );

  const prefAlerts = document.querySelector("[data-pref-alerts]");
  const prefThresh = document.querySelector("[data-pref-threshold]");
  const prefLowCost = document.querySelector("[data-pref-lowcost]");
  const browserNotifBtn = document.querySelector("[data-enable-browser-notif]");
  const notifStatus = document.querySelector("[data-notif-status]");

  if (prefAlerts) {
    const cur = store.load() || { version: 1 };
    prefAlerts.checked = cur.notificationsEnabled !== false;
    prefAlerts.addEventListener("change", () => {
      const p = store.load() || { version: 1 };
      p.notificationsEnabled = prefAlerts.checked;
      store.save(p);
    });
  }
  if (prefThresh) {
    const cur = store.load() || { version: 1 };
    prefThresh.value = String(cur.alertAqiThreshold || 151);
    prefThresh.addEventListener("change", () => {
      const p = store.load() || { version: 1 };
      p.alertAqiThreshold = Number(prefThresh.value);
      store.save(p);
    });
  }
  if (prefLowCost) {
    const cur = store.load() || { version: 1 };
    prefLowCost.checked = cur.preferLowCost !== false;
    prefLowCost.addEventListener("change", () => {
      const p = store.load() || { version: 1 };
      p.preferLowCost = prefLowCost.checked;
      store.save(p);
    });
  }
  browserNotifBtn?.addEventListener("click", async () => {
    if (!("Notification" in window)) {
      if (notifStatus) notifStatus.textContent = "Browser notifications are not supported on this device; in-app alerts still work.";
      return;
    }
    const perm = await Notification.requestPermission();
    const p = store.load() || { version: 1 };
    p.notificationsEnabled = perm === "granted";
    store.save(p);
    if (prefAlerts) prefAlerts.checked = p.notificationsEnabled;
    if (notifStatus) {
      notifStatus.textContent =
        perm === "granted"
          ? "Browser notifications enabled while ClearAir is open. (Closed-tab push notifications are not sent.)"
          : "Permission not granted; in-app alerts remain active.";
    }
  });

  document.querySelector("[data-locale-form]")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[name='lang']");
    if (!btn) return;
    const p = store.load() || { version: 1 };
    p.language = btn.value;
    store.save(p);
  });

  // Clear everything: profile, impact log, saved cities, recent searches, feedback, alerts, chat, cookies.
  const clearBtn = document.querySelector("[data-clear]");
  clearBtn?.addEventListener("click", async () => {
    if (!window.confirm(clearBtn.dataset.confirm)) return;
    store.clear();
    window.ClearAir?.fragCache?.clear();
    window.ClearAir.log.clear();
    window.ClearAir.places?.clear();
    window.ClearAir.recentSearches?.clear();
    window.ClearAir.feedback?.clear();
    window.ClearAir.alerts?.clear();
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
  paintScale();
})();
