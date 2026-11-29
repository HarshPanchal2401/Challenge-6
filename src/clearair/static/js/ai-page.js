// Loads a server-rendered AI fragment (plan / indoor hacks / alternatives) for the saved profile,
// and supports regenerating plans or customizing daily routine activities on /plan.
(() => {
  "use strict";

  const box = document.querySelector("[data-ai-fragment]");
  if (!box) return;
  const kind = box.dataset.aiFragment;
  const needProfile = document.querySelector("[data-need-profile]");
  const errorBox = document.querySelector("[data-error]");
  const dayButtons = document.querySelectorAll("[data-day]");
  const regenBtn = document.querySelector("[data-regenerate]");
  let day = "today";
  let controller;

  async function load(refresh = false) {
    const saved = window.ClearAir?.profile.load();
    const profile = saved || {};
    if (!saved && needProfile) {
      needProfile.classList.remove("hidden");
      needProfile.classList.add("flex");
    }
    controller?.abort();
    controller = new AbortController();
    const fc = window.ClearAir?.fragCache;
    const cacheKey = fc ? fc.key(kind, day) : null;
    if (!refresh && cacheKey) {
      const cached = fc.get(cacheKey);
      if (cached) {
        box.innerHTML = cached;
        box.setAttribute("aria-busy", "false");
        window.ClearAir?.actions?.bind(box);
        return;
      }
    }
    box.setAttribute("aria-busy", "true");
    errorBox.classList.add("hidden");
    try {
      const res = await fetch(`/fragments/${kind}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile, day, refresh: Boolean(refresh) }),
        signal: controller.signal,
      });
      const html = await res.text();
      box.innerHTML = html;
      if (res.ok && cacheKey) fc.set(cacheKey, html);
      window.ClearAir?.actions?.bind(box);
    } catch (err) {
      if (err.name === "AbortError") return;
      errorBox.classList.remove("hidden");
    } finally {
      box.setAttribute("aria-busy", "false");
    }
  }

  // Optional custom daily schedule editor on /plan
  const schedBox = document.querySelector("[data-schedule-box]");
  if (schedBox) {
    const listEl = schedBox.querySelector("[data-sched-list]");
    const kindSel = schedBox.querySelector("[data-sched-kind]");
    const timeInp = schedBox.querySelector("[data-sched-time]");
    const durInp = schedBox.querySelector("[data-sched-dur]");
    const flexInp = schedBox.querySelector("[data-sched-flex]");
    const addBtn = schedBox.querySelector("[data-sched-add]");
    const applyBtn = schedBox.querySelector("[data-sched-apply]");
    const countBadge = schedBox.querySelector("[data-sched-count]");
    const msgFlex = schedBox.dataset.msgFlex || "flexible";
    const msgFixed = schedBox.dataset.msgFixed || "fixed";
    const msgMin = schedBox.dataset.msgMin || "min";
    const msgRemove = schedBox.dataset.msgRemove || "Remove";

    const getActivities = () => {
      const p = window.ClearAir?.profile.load() || { version: 1 };
      return Array.isArray(p.lifestyle?.activities) ? p.lifestyle.activities : [];
    };

    const saveActivities = (acts, dirty = true) => {
      const p = window.ClearAir?.profile.load() || { version: 1 };
      p.lifestyle = { ...(p.lifestyle || {}), activities: acts.slice(0, 12) };
      window.ClearAir?.profile.save(p);
      renderSchedule();
      if (dirty && applyBtn) applyBtn.classList.remove("hidden");
    };

    function renderSchedule() {
      const acts = getActivities();
      if (countBadge) {
        countBadge.textContent = String(acts.length);
        countBadge.classList.toggle("hidden", acts.length === 0);
      }
      listEl.replaceChildren(
        ...acts.map((a, idx) => {
          const li = document.createElement("li");
          li.className = "flex items-center justify-between gap-2 rounded-xl border border-border bg-background px-3 py-2";
          const label = kindSel.querySelector(`option[value="${a.kind}"]`)?.textContent || a.kind;
          const span = document.createElement("span");
          span.textContent = `${a.preferredTime} · ${label} (${a.durationMin} ${msgMin} · ${a.flexible ? msgFlex : msgFixed})`;
          const del = document.createElement("button");
          del.type = "button";
          del.className = "text-xs font-semibold text-danger underline";
          del.textContent = msgRemove;
          del.addEventListener("click", () => saveActivities(acts.filter((_, i) => i !== idx), true));
          li.append(span, del);
          return li;
        }),
      );
    }

    addBtn?.addEventListener("click", () => {
      const acts = getActivities();
      acts.push({
        kind: kindSel.value,
        preferredTime: timeInp.value || "08:00",
        durationMin: Math.max(15, Math.min(720, Number(durInp.value) || 60)),
        flexible: Boolean(flexInp.checked),
      });
      saveActivities(acts, true);
    });
    applyBtn?.addEventListener("click", () => {
      applyBtn.classList.add("hidden");
      load(true);
    });
    renderSchedule();
  }

  dayButtons.forEach((btn) =>
    btn.addEventListener("click", () => {
      day = btn.dataset.day;
      dayButtons.forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
      load(false);
    }),
  );
  regenBtn?.addEventListener("click", () => load(true));
  document.querySelector("[data-retry]")?.addEventListener("click", () => load(false));
  load(false);
})();
