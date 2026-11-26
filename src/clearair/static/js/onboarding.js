// Quick setup: five questions on one screen. Everything else uses sensible defaults, and answers
// are merged into any existing profile so nothing saved earlier is lost.
(() => {
  "use strict";

  const form = document.querySelector("[data-onboarding]");
  if (!form) return;
  const $ = (id) => form.querySelector("#" + id);
  const MOTORISED = ["two_wheeler", "auto_rickshaw", "car_petrol", "car_diesel", "car_cng", "car_ev", "bus", "metro"];
  const DEFAULT_KM = 10;
  const CONDITIONS = { lung: "asthma", heart: "heart_disease", pregnant: "pregnancy" };

  function fill(p) {
    if (!p) return;
    $("kids").checked = (p.household?.children || 0) > 0;
    $("older").checked = (p.household?.elderly || 0) > 0;
    const conds = p.household?.conditions || [];
    for (const [id, cond] of Object.entries(CONDITIONS)) $(id).checked = conds.includes(cond);
    if (p.home?.heatingFuel) $("heating").value = p.home.heatingFuel;
    if (p.lifestyle?.commuteMode) $("commute").value = p.lifestyle.commuteMode;
    $("purifier").checked = Boolean(p.home?.hasPurifier);
  }

  function collect(existing) {
    const p = structuredClone(existing || { version: 1 });
    p.household = { adults: 2, elderly: 0, ...p.household };
    p.home = { ...p.home };
    p.lifestyle = { ...p.lifestyle };
    p.household.children = $("kids").checked ? Math.max(1, p.household.children || 0) : 0;
    p.household.elderly = $("older").checked ? Math.max(1, p.household.elderly || 0) : 0;
    p.household.conditions = Object.entries(CONDITIONS)
      .filter(([id]) => $(id).checked)
      .map(([, cond]) => cond);
    p.home.heatingFuel = $("heating").value;
    p.home.hasPurifier = $("purifier").checked;
    const mode = $("commute").value;
    p.lifestyle.commuteMode = mode;
    if (MOTORISED.includes(mode) && !p.lifestyle.commuteKmOneWay) p.lifestyle.commuteKmOneWay = DEFAULT_KM;
    if (mode === "none") p.lifestyle.commuteKmOneWay = 0;
    return p;
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const store = window.ClearAir.profile;
    if (store.save(collect(store.load()))) window.location.href = "/plan";
    else form.querySelector("[data-save-error]").classList.remove("hidden");
  });

  fill(window.ClearAir.profile.load());
})();
