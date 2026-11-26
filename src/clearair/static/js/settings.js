// Settings: show whether a profile is saved, and clear all local data (profile + location cookie).
(() => {
  "use strict";

  const status = document.querySelector("[data-profile-status]");
  if (status) {
    const has = Boolean(window.ClearAir?.profile.load());
    status.textContent = has ? status.dataset.set : status.dataset.none;
  }

  const clearBtn = document.querySelector("[data-clear]");
  clearBtn?.addEventListener("click", async () => {
    if (!window.confirm(clearBtn.dataset.confirm)) return;
    window.ClearAir?.profile.clear();
    window.ClearAir?.log.clear();
    try {
      await fetch("/settings/clear", { method: "POST" });
    } catch {
      /* the local profile is already gone */
    }
    document.querySelector("[data-cleared]").hidden = false;
    if (status) status.textContent = status.dataset.none;
  });
})();
