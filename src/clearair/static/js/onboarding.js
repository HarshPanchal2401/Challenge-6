// Four-step, skippable onboarding wizard. Without JS all steps show and the form simply can't save.
(() => {
  "use strict";

  const form = document.querySelector("[data-wizard]");
  if (!form) return;
  const steps = [...form.querySelectorAll("[data-step]")];
  const total = steps.length;
  const label = document.querySelector("[data-step-label]");
  const bar = document.querySelector("[data-progress]");
  const back = form.querySelector("[data-back]");
  const next = form.querySelector("[data-next]");
  const finish = form.querySelector("[data-finish]");
  let current = 0;

  const get = (obj, path) => path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
  function set(obj, path, value) {
    const keys = path.split(".");
    const last = keys.pop();
    keys.reduce((o, k) => (o[k] ??= {}), obj)[last] = value;
  }

  function fields() {
    return [...form.querySelectorAll("[data-path]")];
  }

  function fill(profile) {
    if (!profile) return;
    for (const el of fields()) {
      const value = get(profile, el.dataset.path);
      if (value == null) continue;
      if (el.type === "checkbox") {
        el.checked = el.dataset.value ? value.includes(el.dataset.value) : Boolean(value);
      } else {
        el.value = value;
      }
    }
    const goals = profile.lifestyle?.goals;
    if (goals?.length) form.querySelector("[name=priority]").value = goals[0];
  }

  function collect() {
    const profile = { version: 1 };
    for (const el of fields()) {
      const path = el.dataset.path;
      if (el.type === "checkbox" && el.dataset.value) {
        const list = get(profile, path) || [];
        if (el.checked) list.push(el.dataset.value);
        set(profile, path, list);
      } else if (el.type === "checkbox") {
        set(profile, path, el.checked);
      } else if (el.type === "number") {
        if (el.value !== "") set(profile, path, Number(el.value));
      } else if (el.value !== "") {
        set(profile, path, el.value);
      }
    }
    const first = form.querySelector("[name=priority]").value;
    const all = ["health", "emissions", "money"];
    set(profile, "lifestyle.goals", [first, ...all.filter((g) => g !== first)]);
    return profile;
  }

  function show(index) {
    current = Math.max(0, Math.min(total - 1, index));
    steps.forEach((s, i) => (s.hidden = i !== current));
    back.hidden = current === 0;
    next.hidden = current === total - 1;
    finish.hidden = current !== total - 1;
    label.textContent = label.dataset.template.replace("{n}", current + 1).replace("{total}", total);
    bar.value = current + 1;
    steps[current].querySelector("h2")?.focus();
  }

  function valid() {
    const inputs = [...steps[current].querySelectorAll("input, select")];
    return inputs.every((i) => i.reportValidity());
  }

  function save() {
    const ok = window.ClearAir.profile.save(collect());
    if (!ok) {
      document.querySelector("[data-save-error]").hidden = false;
      return;
    }
    window.location.href = "/plan";
  }

  next.addEventListener("click", () => valid() && show(current + 1));
  back.addEventListener("click", () => show(current - 1));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (valid()) save();
  });
  document.querySelector("[data-skip]")?.addEventListener("click", () => {
    window.ClearAir.profile.save(collect()); // defaults for anything left blank
    window.location.href = "/plan";
  });

  fill(window.ClearAir.profile.load());
  show(0);
})();
