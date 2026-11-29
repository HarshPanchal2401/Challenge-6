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
    fragCache: {
      key(kind, extra = "") {
        const card = document.querySelector("[data-place-card]");
        const loc = card ? `${card.dataset.lat},${card.dataset.lon}` : "none";
        const lang = document.documentElement.lang || "en";
        let prof = "";
        try {
          prof = localStorage.getItem("clearair-profile") || "";
        } catch {
          prof = "";
        }
        // Lightweight FNV-1a hash so keys stay short in sessionStorage
        const raw = `${loc}|${lang}|${extra}|${prof}`;
        let h = 2166136261;
        for (let i = 0; i < raw.length; i++) {
          h ^= raw.charCodeAt(i);
          h = Math.imul(h, 16777619);
        }
        return `clearair-frag:v1:${kind}:${(h >>> 0).toString(36)}`;
      },
      get(k, maxAgeMs = 15 * 60 * 1000) {
        try {
          const item = JSON.parse(sessionStorage.getItem(k) || "null");
          if (item && typeof item.html === "string" && Date.now() - item.ts < maxAgeMs) {
            return item.html;
          }
        } catch {
          /* ignore */
        }
        return null;
      },
      set(k, html) {
        try {
          sessionStorage.setItem(k, JSON.stringify({ ts: Date.now(), html }));
        } catch {
          /* quota exceeded: skip caching */
        }
      },
      clear() {
        try {
          Object.keys(sessionStorage)
            .filter((k) => k.startsWith("clearair-frag:"))
            .forEach((k) => sessionStorage.removeItem(k));
        } catch {
          /* ignore */
        }
      },
    },
  });
})();

// The saved city's live air level in the menu card ("Moderate air · AQI 92").
(() => {
  "use strict";

  const cards = document.querySelectorAll("[data-place-card]");
  if (!cards.length) return;
  const first = cards[0];
  const paintPlace = (air) => {
    if (!air) return;
    const prefScale = window.ClearAir?.profile?.load()?.aqiScale || "us";
    const reading = (prefScale === "in" && air.current.naqi)
      ? air.current.naqi
      : (prefScale === "eu" && air.current.eu)
        ? air.current.eu
        : air.current.us;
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
        .replace("{aqi}", reading.display);
      card.classList.remove("lvl-unknown");
      card.classList.add(`lvl-${level}`);
      card.querySelector("[data-place-text]").textContent = text;
    });
  };
  const airKey = window.ClearAir?.fragCache?.key("place-air", `${first.dataset.lat},${first.dataset.lon}`);
  const cachedAir = airKey ? window.ClearAir.fragCache.get(airKey, 10 * 60 * 1000) : null;
  if (cachedAir) {
    try {
      paintPlace(JSON.parse(cachedAir));
    } catch {
      /* ignore corrupt cache */
    }
  } else {
    fetch(`/api/air-quality?lat=${first.dataset.lat}&lon=${first.dataset.lon}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((air) => {
        if (!air) return;
        if (airKey) window.ClearAir.fragCache.set(airKey, JSON.stringify(air));
        paintPlace(air);
      })
      .catch(() => {
        /* offline: the card keeps its neutral look */
      });
  }
})();

// Popovers: <details class="pop"> opens on hover (mouse) or tap, floats over the page and scrolls.
(() => {
  "use strict";
  const timers = new WeakMap();
  const place = (d) => {
    d.classList.remove("pop-end", "pop-up");
    const panel = d.querySelector(":scope > :not(summary)");
    if (!panel) return;
    const r = panel.getBoundingClientRect();
    if (r.right > window.innerWidth - 8) d.classList.add("pop-end");
    const s = d.querySelector(":scope > summary").getBoundingClientRect();
    if (r.bottom > window.innerHeight - 8 && s.top > window.innerHeight - s.bottom) d.classList.add("pop-up");
  };
  const closeOthers = (keep) =>
    document.querySelectorAll("details.pop[open]").forEach((d) => {
      if (d !== keep && !d.contains(keep)) {
        d.open = false;
        delete d.dataset.pinned;
      }
    });
  document.addEventListener(
    "toggle",
    (e) => {
      const d = e.target;
      if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("pop")) return;
      if (d.open) {
        closeOthers(d);
        place(d);
      } else delete d.dataset.pinned;
    },
    true,
  );
  document.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "mouse") return;
    const d = e.target.closest?.("details.pop");
    if (!d) return;
    clearTimeout(timers.get(d));
    if (!d.open) timers.set(d, setTimeout(() => (d.open = true), 120));
  });
  document.addEventListener("pointerout", (e) => {
    if (e.pointerType !== "mouse") return;
    const d = e.target.closest?.("details.pop");
    if (!d || d.contains(e.relatedTarget)) return;
    clearTimeout(timers.get(d));
    if (d.open && !d.dataset.pinned) timers.set(d, setTimeout(() => (d.open = false), 250));
  });
  // A click on an already-open (hovered) popover pins it instead of closing it.
  document.addEventListener("click", (e) => {
    const sum = e.target.closest?.("details.pop > summary");
    if (sum) {
      const d = sum.parentElement;
      if (d.open && !d.dataset.pinned && e.pointerType === "mouse") {
        e.preventDefault();
        d.dataset.pinned = "1";
      }
      return;
    }
    if (!e.target.closest?.("details.pop")) closeOthers(null);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const d = document.querySelector("details.pop[open]");
    if (d) {
      closeOthers(null);
      d.querySelector("summary")?.focus();
    }
    const mobileMenu = document.querySelector("[data-mobile-menu][open]");
    if (mobileMenu) {
      mobileMenu.open = false;
      mobileMenu.querySelector("summary")?.focus();
    }
  });

  document.addEventListener("click", (e) => {
    const mobileMenu = document.querySelector("[data-mobile-menu][open]");
    if (mobileMenu && !mobileMenu.contains(e.target)) mobileMenu.open = false;
  });

  // Quick 1-click saved city switcher underneath the sidebar/header place card.
  document.addEventListener("DOMContentLoaded", () => {
    const allPlaces = window.ClearAir?.places?.all?.() || [];
    if (allPlaces.length < 2) return;
    document.querySelectorAll("[data-place-wrap]").forEach((wrap) => {
      const card = wrap.querySelector("[data-place-card]");
      const tray = wrap.querySelector("[data-quick-cities]");
      if (!card || !tray) return;
      const curLat = Number(card.dataset.lat).toFixed(2);
      const curLon = Number(card.dataset.lon).toFixed(2);
      const others = allPlaces.filter(
        (p) => Number(p.lat).toFixed(2) !== curLat || Number(p.lon).toFixed(2) !== curLon,
      );
      if (!others.length) return;
      tray.classList.remove("hidden");
      tray.classList.add("flex");
      tray.replaceChildren(
        ...others.slice(0, 3).map((p) => {
          const form = document.createElement("form");
          form.action = "/location";
          form.method = "post";
          for (const [k, v] of [
            ["lat", p.lat],
            ["lon", p.lon],
            ["name", p.name],
            ["region", p.region || ""],
            ["country", p.country || ""],
            ["cc", p.cc || ""],
            ["next", tray.dataset.next || "/dashboard"],
          ]) {
            const inp = document.createElement("input");
            inp.type = "hidden";
            inp.name = k;
            inp.value = String(v);
            form.append(inp);
          }
          const btn = document.createElement("button");
          btn.type = "submit";
          btn.className = "quick-city-pill";
          btn.textContent = p.name;
          form.append(btn);
          return form;
        }),
      );
    });
  });
})();
