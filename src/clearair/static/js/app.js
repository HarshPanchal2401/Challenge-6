// ClearAir global script: kept tiny on purpose (fast on 3G, works without a framework).
// The no-flash theme bootstrap lives inline in <head> (base.html); this file wires the toggle.
(() => {
  "use strict";

  const KEY = "clearair-theme";
  const MODES = ["system", "light", "dark"];
  const media = window.matchMedia("(prefers-color-scheme: dark)");

  const read = () => {
    try {
      const v = localStorage.getItem(KEY);
      return MODES.includes(v) ? v : "system";
    } catch {
      return "system";
    }
  };

  const write = (mode) => {
    try {
      localStorage.setItem(KEY, mode);
    } catch {
      /* private mode / storage blocked: theme still applies for this page view */
    }
  };

  const apply = (mode) => {
    const dark = mode === "dark" || (mode === "system" && media.matches);
    document.documentElement.classList.toggle("dark", dark);
    document.documentElement.dataset.themeMode = mode;

    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.querySelectorAll("[data-theme-icon]").forEach((el) => {
        el.hidden = el.dataset.themeIcon !== mode;
      });
      const name = btn.dataset[`mode${mode[0].toUpperCase()}${mode.slice(1)}`] || mode;
      btn.setAttribute("aria-label", (btn.dataset.labelTemplate || "{mode}").replace("{mode}", name));
    });
  };

  document.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-theme-toggle]");
    if (!btn) return;
    const next = MODES[(MODES.indexOf(read()) + 1) % MODES.length];
    write(next);
    apply(next);
  });

  media.addEventListener("change", () => {
    if (read() === "system") apply("system");
  });

  apply(read());
})();
