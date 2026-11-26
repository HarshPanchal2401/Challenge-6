// Location picker enhancements: search-as-you-type and "use my location".
// Without JS the picker still works (search form -> results page -> POST to save).
(() => {
  "use strict";

  document.querySelectorAll("[data-location-picker]").forEach((picker) => {
    const searchForm = picker.querySelector("[data-location-search]");
    const input = searchForm.querySelector("input[name=q]");
    const next = searchForm.querySelector("input[name=next]").value;
    const results = picker.querySelector("#location-results");
    let timer;
    let controller;

    input.addEventListener("input", () => {
      clearTimeout(timer);
      const q = input.value.trim();
      if (q.length < 2) return;
      timer = setTimeout(async () => {
        controller?.abort();
        controller = new AbortController();
        try {
          const params = new URLSearchParams({ q, next });
          const res = await fetch(`/location/results?${params}`, { signal: controller.signal });
          // Server-rendered, auto-escaped fragment from our own origin.
          if (res.ok) results.innerHTML = await res.text();
        } catch {
          /* aborted or offline: the Search button still works */
        }
      }, 350);
    });

    const geoButton = picker.querySelector("[data-use-location]");
    const deviceForm = picker.querySelector("[data-device-form]");
    const status = picker.querySelector("[data-geo-status]");
    if (!("geolocation" in navigator) || !geoButton) return;
    geoButton.hidden = false;
    geoButton.addEventListener("click", () => {
      status.textContent = status.dataset.locating;
      geoButton.disabled = true;
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          // Rounded to ~11 km before it leaves the device (the server rounds again).
          deviceForm.lat.value = pos.coords.latitude.toFixed(1);
          deviceForm.lon.value = pos.coords.longitude.toFixed(1);
          deviceForm.submit();
        },
        () => {
          status.textContent = status.dataset.denied;
          geoButton.disabled = false;
        },
        { enableHighAccuracy: false, timeout: 10000, maximumAge: 600000 },
      );
    });
  });
})();
