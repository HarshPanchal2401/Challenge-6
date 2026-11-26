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

  window.ClearAir = Object.assign(window.ClearAir || {}, { profile: localStore });
})();
