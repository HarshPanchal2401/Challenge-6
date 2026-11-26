// Loads a server-rendered AI fragment (plan / indoor hacks / alternatives) for the saved profile.
// The profile is sent only to our own server, which strips it to counts and flags before any LLM call.
(() => {
  "use strict";

  const box = document.querySelector("[data-ai-fragment]");
  if (!box) return;
  const kind = box.dataset.aiFragment;
  const needProfile = document.querySelector("[data-need-profile]");
  const errorBox = document.querySelector("[data-error]");
  const dayButtons = document.querySelectorAll("[data-day]");
  let day = "today";
  let controller;

  async function load() {
    // No profile? Show general advice (the server uses defaults) with a gentle nudge to personalise.
    const saved = window.ClearAir?.profile.load();
    const profile = saved || {};
    if (!saved) {
      needProfile.classList.remove("hidden");
      needProfile.classList.add("flex");
    }
    controller?.abort();
    controller = new AbortController();
    box.setAttribute("aria-busy", "true");
    errorBox.classList.add("hidden");
    try {
      const res = await fetch(`/fragments/${kind}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile, day }),
        signal: controller.signal,
      });
      // Server-rendered, auto-escaped HTML from our own origin (also used for 4xx/5xx messages).
      box.innerHTML = await res.text();
      window.ClearAir?.actions?.bind(box);
    } catch (err) {
      if (err.name === "AbortError") return;
      errorBox.classList.remove("hidden");
    } finally {
      box.setAttribute("aria-busy", "false");
    }
  }

  dayButtons.forEach((btn) =>
    btn.addEventListener("click", () => {
      day = btn.dataset.day;
      dayButtons.forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
      load();
    }),
  );
  document.querySelector("[data-retry]")?.addEventListener("click", load);
  load();
})();
