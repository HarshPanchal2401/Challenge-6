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
  window.ClearAir = Object.assign(window.ClearAir || {}, {
    theme: { get: read, set: (mode) => (MODES.includes(mode) ? (write(mode), apply(mode)) : null) },
  });
})();

// The saved city's live air level in the menu card ("Moderate air · AQI 92").
(() => {
  "use strict";

  const cards = document.querySelectorAll("[data-place-card]");
  if (!cards.length) return;
  const first = cards[0];
  fetch(`/api/air-quality?lat=${first.dataset.lat}&lon=${first.dataset.lon}`)
    .then((res) => (res.ok ? res.json() : null))
    .then((air) => {
      if (!air) return;
      const level = air.current.us.level;
      cards.forEach((card) => {
        let names = [];
        try {
          names = JSON.parse(card.dataset.labels);
        } catch {
          /* fall back to the number only */
        }
        const text = (card.dataset.template || "{category} · AQI {aqi}")
          .replace("{category}", names[level] || "")
          .replace("{aqi}", air.current.us.display);
        card.classList.remove("lvl-unknown");
        card.classList.add(`lvl-${level}`);
        card.querySelector("[data-place-text]").textContent = text;
      });
    })
    .catch(() => {
      /* offline: the card keeps its neutral look */
    });
})();
