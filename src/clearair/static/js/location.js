// Location picker enhancements: search-as-you-type, recent searches, saved multi-city switcher, and device GPS.
// Without JS the picker still works (search form -> results page -> POST to save).
(() => {
  "use strict";

  document.querySelectorAll("[data-location-picker]").forEach((picker) => {
    const searchForm = picker.querySelector("[data-location-search]");
    const input = searchForm.querySelector("input[name=q]");
    const next = searchForm.querySelector("input[name=next]").value;
    const results = picker.querySelector("#location-results");
    const savedBox = picker.querySelector("[data-saved-cities-box]");
    const savedWrap = picker.querySelector("[data-saved-cities]");
    const recentBox = picker.querySelector("[data-recent-searches-box]");
    const recentWrap = picker.querySelector("[data-recent-searches]");
    let timer;
    let controller;

    async function runSearch(q) {
      controller?.abort();
      controller = new AbortController();
      try {
        const params = new URLSearchParams({ q, next });
        const res = await fetch(`/location/results?${params}`, { signal: controller.signal });
        if (res.ok) {
          results.innerHTML = await res.text();
          window.ClearAir?.recentSearches?.add(q);
          renderRecent();
        }
      } catch {
        /* aborted or offline: the Search button still works */
      }
    }

    function renderSaved() {
      const places = window.ClearAir?.places?.all() || [];
      if (!savedBox || !savedWrap) return;
      savedBox.classList.toggle("hidden", places.length === 0);
      savedBox.classList.toggle("flex", places.length > 0);
      savedWrap.replaceChildren(
        ...places.map((p) => {
          const wrap = document.createElement("div");
          wrap.className = "inline-flex items-center gap-1 rounded-full border border-input bg-card pe-2";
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
            ["next", next],
          ]) {
            const inp = document.createElement("input");
            inp.type = "hidden";
            inp.name = k;
            inp.value = String(v);
            form.append(inp);
          }
          const btn = document.createElement("button");
          btn.type = "submit";
          btn.className = "min-h-11 ps-3 pe-1.5 text-sm font-medium hover:text-primary";
          btn.textContent = p.country ? `${p.name}, ${p.country}` : p.name;
          form.append(btn);

          const del = document.createElement("button");
          del.type = "button";
          del.className = "text-xs text-muted-foreground hover:text-danger px-1";
          del.setAttribute("aria-label", `Remove ${p.name}`);
          del.textContent = "×";
          del.addEventListener("click", () => {
            window.ClearAir.places.remove(p.lat, p.lon);
            renderSaved();
          });
          wrap.append(form, del);
          return wrap;
        }),
      );
    }

    function renderRecent() {
      const items = window.ClearAir?.recentSearches?.all() || [];
      if (!recentBox || !recentWrap) return;
      recentBox.classList.toggle("hidden", items.length === 0);
      recentBox.classList.toggle("flex", items.length > 0);
      recentWrap.replaceChildren(
        ...items.map((q) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "choice text-xs";
          btn.textContent = q;
          btn.addEventListener("click", () => {
            input.value = q;
            runSearch(q);
          });
          return btn;
        }),
      );
    }

    picker.addEventListener("submit", (e) => {
      const form = e.target;
      if (form === searchForm) {
        window.ClearAir?.recentSearches?.add(input.value);
        return;
      }
      if (form.matches("form[action='/location'][method='post']") && form.lat?.value) {
        window.ClearAir?.places?.add({
          lat: form.lat.value,
          lon: form.lon.value,
          name: form.name?.value || "",
          region: form.region?.value || "",
          country: form.country?.value || "",
          cc: form.cc?.value || "",
        });
      }
    });

    input.addEventListener("input", () => {
      clearTimeout(timer);
      const q = input.value.trim();
      if (q.length < 2) return;
      timer = setTimeout(() => runSearch(q), 350);
    });

    const geoButton = picker.querySelector("[data-use-location]");
    const deviceForm = picker.querySelector("[data-device-form]");
    const status = picker.querySelector("[data-geo-status]");
    if ("geolocation" in navigator && geoButton) {
      geoButton.hidden = false;
      geoButton.addEventListener("click", () => {
        status.textContent = status.dataset.locating;
        geoButton.disabled = true;
        navigator.geolocation.getCurrentPosition(
          (pos) => {
            // Rounded to ~11 km before it leaves the device (the server rounds again).
            deviceForm.lat.value = pos.coords.latitude.toFixed(1);
            deviceForm.lon.value = pos.coords.longitude.toFixed(1);
            window.ClearAir?.places?.add({
              lat: deviceForm.lat.value,
              lon: deviceForm.lon.value,
              name: "My location",
            });
            deviceForm.submit();
          },
          () => {
            status.textContent = status.dataset.denied;
            geoButton.disabled = false;
          },
          { enableHighAccuracy: false, timeout: 10000, maximumAge: 600000 },
        );
      });
    }

    renderSaved();
    renderRecent();
  });
})();
