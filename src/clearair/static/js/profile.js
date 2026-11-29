// Household profile store. The profile lives ONLY in this browser (no account, no server copy).
// Everything goes through small local stores so storage backends can change without touching pages.
(() => {
  "use strict";

  const KEY = "clearair-profile";
  const LOG_KEY = "clearair-log";
  const PLACES_KEY = "clearair-saved-places";
  const RECENT_KEY = "clearair-recent-searches";
  const FEEDBACK_KEY = "clearair-feedback";
  const ALERTS_KEY = "clearair-alerts-seen";

  const readJson = (k, fallback) => {
    try {
      const raw = localStorage.getItem(k);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  };
  const writeJson = (k, val) => {
    try {
      localStorage.setItem(k, JSON.stringify(val));
      return true;
    } catch {
      return false;
    }
  };

  /** @type {{load(): object|null, save(profile: object): boolean, clear(): void}} */
  const localStore = {
    load() {
      return readJson(KEY, null);
    },
    save(profile) {
      return writeJson(KEY, { ...profile, version: 1 });
    },
    clear() {
      try {
        localStorage.removeItem(KEY);
      } catch {
        /* nothing to clear */
      }
    },
  };

  const logStore = {
    today: () => new Date().toLocaleDateString("sv-SE"),
    all: () => readJson(LOG_KEY, {}),
    counts() {
      const log = readJson(LOG_KEY, {});
      return Object.fromEntries(Object.entries(log).map(([id, days]) => [id, days.length]));
    },
    doneOn(day) {
      return Object.entries(readJson(LOG_KEY, {}))
        .filter(([, days]) => Array.isArray(days) && days.includes(day))
        .map(([id]) => id);
    },
    toggle(id, day) {
      const log = readJson(LOG_KEY, {});
      const days = new Set(log[id] || []);
      if (days.has(day)) days.delete(day);
      else days.add(day);
      log[id] = [...days].slice(-366);
      writeJson(LOG_KEY, log);
    },
    clear() {
      try {
        localStorage.removeItem(LOG_KEY);
      } catch {
        /* nothing to clear */
      }
    },
  };

  const placesStore = {
    all() {
      const v = readJson(PLACES_KEY, []);
      return Array.isArray(v) ? v : [];
    },
    add(place) {
      if (!place || place.lat == null || place.lon == null) return;
      const lat = Number(Number(place.lat).toFixed(1));
      const lon = Number(Number(place.lon).toFixed(1));
      const list = placesStore.all().filter((p) => !(p.lat === lat && p.lon === lon));
      list.unshift({
        lat,
        lon,
        name: String(place.name || "My location").slice(0, 80),
        region: String(place.region || "").slice(0, 80),
        country: String(place.country || "").slice(0, 80),
        cc: String(place.cc || "").slice(0, 2),
      });
      writeJson(PLACES_KEY, list.slice(0, 8));
    },
    remove(lat, lon) {
      const list = placesStore.all().filter((p) => !(p.lat === lat && p.lon === lon));
      writeJson(PLACES_KEY, list);
    },
    clear() {
      try {
        localStorage.removeItem(PLACES_KEY);
      } catch {
        /* nothing */
      }
    },
  };

  const recentStore = {
    all() {
      const v = readJson(RECENT_KEY, []);
      return Array.isArray(v) ? v : [];
    },
    add(q) {
      const clean = String(q || "").trim().slice(0, 80);
      if (clean.length < 2) return;
      const list = recentStore.all().filter((x) => x.toLowerCase() !== clean.toLowerCase());
      list.unshift(clean);
      writeJson(RECENT_KEY, list.slice(0, 5));
    },
    clear() {
      try {
        localStorage.removeItem(RECENT_KEY);
      } catch {
        /* nothing */
      }
    },
  };

  const feedbackStore = {
    all() {
      return readJson(FEEDBACK_KEY, {});
    },
    set(id, vote) {
      if (!id) return;
      const all = feedbackStore.all();
      all[id] = vote;
      writeJson(FEEDBACK_KEY, all);
      // Sync dislikes/skips into the local profile so recommendations adapt.
      const p = localStore.load() || { version: 1 };
      const list = new Set(Array.isArray(p.feedbackDisliked) ? p.feedbackDisliked : []);
      if (vote === "unhelpful" || vote === "skipped") list.add(id);
      else list.delete(id);
      p.feedbackDisliked = [...list].slice(-30);
      localStore.save(p);
    },
    clear() {
      try {
        localStorage.removeItem(FEEDBACK_KEY);
      } catch {
        /* nothing */
      }
    },
  };

  const alertsStore = {
    wasSentToday(key) {
      const day = logStore.today();
      const seen = readJson(ALERTS_KEY, {});
      return seen[key] === day;
    },
    markSentToday(key) {
      const day = logStore.today();
      const seen = readJson(ALERTS_KEY, {});
      seen[key] = day;
      writeJson(ALERTS_KEY, seen);
    },
    clear() {
      try {
        localStorage.removeItem(ALERTS_KEY);
      } catch {
        /* nothing */
      }
    },
  };

  window.ClearAir = Object.assign(window.ClearAir || {}, {
    profile: localStore,
    log: logStore,
    places: placesStore,
    recentSearches: recentStore,
    feedback: feedbackStore,
    alerts: alertsStore,
  });
})();
