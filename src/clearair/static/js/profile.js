// Household profile store. The profile lives ONLY in this browser (no account, no server copy).
// Everything goes through the small `ProfileStore` interface below, so the storage backend
// (localStorage today; IndexedDB or an account-backed store later) can change without touching pages.
(() => {
  "use strict";

  const KEY = "clearair-profile";

  /** @typedef {{load(): object|null, save(profile: object): boolean, clear(): void}} ProfileStore */

  /** @type {ProfileStore} */
  const localStore = {
    load() {
      try {
        const raw = localStorage.getItem(KEY);
        return raw ? JSON.parse(raw) : null;
      } catch {
        return null; // private mode, blocked storage, or corrupt data
      }
    },
    save(profile) {
      try {
        localStorage.setItem(KEY, JSON.stringify({ ...profile, version: 1 }));
        return true;
      } catch {
        return false;
      }
    },
    clear() {
      try {
        localStorage.removeItem(KEY);
      } catch {
        /* nothing to clear */
      }
    },
  };

  // Log of "I did this today" ticks for the impact tracker: { actionId: ["2026-11-26", ...] }.
  const LOG_KEY = "clearair-log";
  const readLog = () => {
    try {
      return JSON.parse(localStorage.getItem(LOG_KEY)) || {};
    } catch {
      return {};
    }
  };
  const writeLog = (log) => {
    try {
      localStorage.setItem(LOG_KEY, JSON.stringify(log));
    } catch {
      /* storage unavailable: ticks last until the page closes */
    }
  };
  const logStore = {
    today: () => new Date().toLocaleDateString("sv-SE"), // local date as YYYY-MM-DD
    all: () => readLog(),
    counts() {
      const log = readLog();
      return Object.fromEntries(Object.entries(log).map(([id, days]) => [id, days.length]));
    },
    doneOn(day) {
      return Object.entries(readLog()).filter(([, days]) => days.includes(day)).map(([id]) => id);
    },
    toggle(id, day) {
      const log = readLog();
      const days = new Set(log[id] || []);
      if (days.has(day)) days.delete(day);
      else days.add(day);
      log[id] = [...days].slice(-366);
      writeLog(log);
    },
    clear() {
      try {
        localStorage.removeItem(LOG_KEY);
      } catch {
        /* nothing to clear */
      }
    },
  };

  window.ClearAir = Object.assign(window.ClearAir || {}, { profile: localStore, log: logStore });
})();
