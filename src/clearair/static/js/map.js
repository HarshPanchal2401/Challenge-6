// Today: live AQI map (Leaflet + OpenStreetMap) and the city's AQI history.
(() => {
  "use strict";

  const LEVEL_TOPS = [50, 100, 150, 200, 300];
  const levelOf = (aqi) => (aqi == null ? null : LEVEL_TOPS.findIndex((t) => aqi <= t) + 1 || 6) - 1;

  const airDetails = document.querySelector("[data-air-details]");

  function whenExploring(load) {
    if (!airDetails || airDetails.open) {
      load();
      return;
    }
    function onToggle() {
      if (!airDetails.open) return;
      airDetails.removeEventListener("toggle", onToggle);
      load();
    }
    airDetails.addEventListener("toggle", onToggle);
  }

  // ------------------------------------------------------------------ map --
  const box = document.querySelector("[data-air-map]");
  if (box) {
    const canvas = box.querySelector("[data-map-canvas]");
    const list = box.querySelector("[data-map-list]");
    const names = JSON.parse(box.dataset.names || "[]");
    let points = [];
    let scope = "nearby";
    let sort = "desc";
    let map;
    const markers = new Map();

    const pin = (p) =>
      window.L.divIcon({
        className: "",
        html: `<span class="aqi-pin ${p.kind === "you" ? "pin-you " : ""}pin-${p.level ?? "none"}">${p.aqi ?? "–"}</span>`,
        iconSize: p.kind === "you" ? [44, 44] : [34, 34],
        iconAnchor: p.kind === "you" ? [22, 22] : [17, 17],
      });

    const label = (p) => (p.kind === "you" ? box.dataset.you : p.name);

    function render() {
      const shown = points.filter((p) => p.kind === "you" || p.kind === scope);
      markers.forEach((m, p) => {
        const on = shown.includes(p);
        if (on && !map.hasLayer(m)) m.addTo(map);
        if (!on && map.hasLayer(m)) m.remove();
      });
      const bounds = window.L.latLngBounds(shown.map((p) => [p.lat, p.lon]));
      map.fitBounds(bounds, { padding: [30, 30], maxZoom: 10 });

      const ranked = shown.filter((p) => p.aqi != null).sort((a, b) => (sort === "desc" ? b.aqi - a.aqi : a.aqi - b.aqi));
      list.replaceChildren(
        ...ranked.map((p, i) => {
          const li = document.createElement("li");
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "flex w-full min-h-11 items-center gap-3 rounded-xl px-2.5 text-start hover:bg-muted";
          const rank = document.createElement("span");
          rank.className = "w-5 text-xs font-semibold text-muted-foreground";
          rank.textContent = String(i + 1);
          const dot = document.createElement("span");
          dot.className = `aqi-pin pin-${p.level ?? "none"} !size-8 !text-[11px]`;
          dot.textContent = String(p.aqi);
          const text = document.createElement("span");
          text.className = "flex min-w-0 flex-1 flex-col";
          const n = document.createElement("strong");
          n.className = "truncate text-sm" + (p.kind === "you" ? " text-primary" : "");
          n.textContent = label(p);
          const c = document.createElement("span");
          c.className = "truncate text-xs text-muted-foreground";
          const cat = names[p.level] || "";
          c.textContent = p.distance_km ? `${cat} · ${p.distance_km} km` : cat;
          text.append(n, c);
          btn.append(rank, dot, text);
          btn.addEventListener("click", () => {
            map.flyTo([p.lat, p.lon], Math.max(map.getZoom(), 9));
            markers.get(p)?.openPopup();
          });
          li.append(btn);
          return li;
        }),
      );
    }

    function pressed(attr, value) {
      box.querySelectorAll(`[${attr}]`).forEach((b) => b.setAttribute("aria-pressed", String(b.getAttribute(attr) === value)));
    }
    box.querySelectorAll("[data-map-scope]").forEach((b) =>
      b.addEventListener("click", () => {
        scope = b.dataset.mapScope;
        pressed("data-map-scope", scope);
        if (map) render();
      }),
    );
    box.querySelectorAll("[data-map-sort]").forEach((b) =>
      b.addEventListener("click", () => {
        sort = b.dataset.mapSort;
        pressed("data-map-sort", sort);
        if (map) render();
      }),
    );

    function start() {
      if (!window.L) return setTimeout(start, 150);
      map = window.L.map(canvas, { scrollWheelZoom: false }).setView([+box.dataset.lat, +box.dataset.lon], 9);
      window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 18,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      }).addTo(map);
      // Zoom with Ctrl + mouse wheel (or Cmd + scroll on macOS) without hijacking normal page scroll.
      let zoomCooldown = 0;
      canvas.addEventListener(
        "wheel",
        (e) => {
          if (!e.ctrlKey && !e.metaKey) return;
          e.preventDefault();
          const now = Date.now();
          if (now - zoomCooldown < 90 || !e.deltaY) return;
          zoomCooldown = now;
          const next = map.getZoom() + (e.deltaY < 0 ? 1 : -1);
          const bounded = Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), next));
          map.setZoomAround(map.mouseEventToLatLng(e), bounded);
        },
        { passive: false },
      );
      const mapKey = window.ClearAir?.fragCache?.key("air-map", `${box.dataset.lat},${box.dataset.lon}`);
      const cachedMap = mapKey ? window.ClearAir.fragCache.get(mapKey, 15 * 60 * 1000) : null;
      const applyMap = (data) => {
        points = data.points;
        points.forEach((p) => {
          const m = window.L.marker([p.lat, p.lon], { icon: pin(p), zIndexOffset: p.kind === "you" ? 1000 : 0, title: label(p) });
          m.bindPopup(`<strong>${label(p).replace(/[<>&]/g, "")}</strong><br>US AQI ${p.aqi ?? "–"} · ${names[p.level] || ""}`);
          markers.set(p, m);
        });
        render();
      };
      if (cachedMap) {
        try {
          applyMap(JSON.parse(cachedMap));
          return;
        } catch {
          /* fall through to fetch */
        }
      }
      fetch(`/api/air-map?lat=${box.dataset.lat}&lon=${box.dataset.lon}`)
        .then((r) => (r.ok ? r.json() : Promise.reject(r)))
        .then((data) => {
          if (mapKey) window.ClearAir.fragCache.set(mapKey, JSON.stringify(data));
          applyMap(data);
        })
        .catch(() => {
          list.replaceChildren(Object.assign(document.createElement("li"), { className: "text-sm text-muted-foreground", textContent: "–" }));
        });
    }
    whenExploring(start);
    airDetails?.addEventListener("toggle", () => {
      if (airDetails.open) map?.invalidateSize();
    });
  }

  // -------------------------------------------------------------- history --
  const hist = document.querySelector("[data-history]");
  if (hist) {
    const labels = JSON.parse(hist.dataset.labels || "{}");
    const bars = hist.querySelector("[data-hist-bars]");
    const stats = hist.querySelector("[data-hist-stats]");
    const ticks = hist.querySelector("[data-hist-ticks]");
    const fmtDay = (iso, long) =>
      new Date(iso + "T12:00:00").toLocaleDateString(undefined, long ? { weekday: "short", day: "numeric", month: "short" } : { day: "numeric", month: "short" });

    const stat = (title, value, sub, level) => {
      const d = document.createElement("div");
      d.className = `rounded-2xl p-3.5 ${level == null ? "bg-muted" : `lvl lvl-${level}`}`;
      d.innerHTML = '<span class="block text-xs font-semibold"></span><strong class="block text-2xl leading-tight"></strong><span class="block text-xs"></span>';
      d.children[0].textContent = title;
      d.children[1].textContent = value;
      d.children[2].textContent = sub;
      return d;
    };

    async function load(days) {
      try {
        const hk = window.ClearAir?.fragCache?.key("air-hist", `${hist.dataset.lat},${hist.dataset.lon},${days}`);
        const cachedHist = hk ? window.ClearAir.fragCache.get(hk, 30 * 60 * 1000) : null;
        let data;
        if (cachedHist) {
          data = JSON.parse(cachedHist);
        } else {
          const res = await fetch(`/api/air-history?lat=${hist.dataset.lat}&lon=${hist.dataset.lon}&days=${days}`);
          data = res.ok ? await res.json() : { days: [] };
          if (res.ok && hk) window.ClearAir.fragCache.set(hk, JSON.stringify(data));
        }
        const rows = data.days;
        if (!rows.length) return;
        const peak = Math.max(...rows.map((r) => r.max), 1);
        bars.replaceChildren(
          ...rows.map((r) => {
            const li = document.createElement("li");
            li.className = "flex h-full flex-1 items-end";
            li.title = `${fmtDay(r.date, true)}: ${labels.avg} ${r.avg}, max ${r.max}`;
            const b = document.createElement("span");
            b.className = `block w-full rounded-t bar-${levelOf(r.avg)}`;
            b.style.height = `${Math.max(4, Math.round((r.avg / peak) * 100))}%`;
            const sr = document.createElement("span");
            sr.className = "sr-only";
            sr.textContent = li.title;
            li.append(sr, b);
            return li;
          }),
        );
        const step = Math.max(1, Math.floor(rows.length / 4));
        ticks.replaceChildren(...rows.filter((_, i) => i % step === 0).map((r) => Object.assign(document.createElement("span"), { textContent: fmtDay(r.date) })));

        const avg = Math.round(rows.reduce((s, r) => s + r.avg, 0) / rows.length);
        const best = rows.reduce((a, b) => (b.avg < a.avg ? b : a));
        const worst = rows.reduce((a, b) => (b.avg > a.avg ? b : a));
        const half = Math.floor(rows.length / 2);
        const first = rows.slice(0, half).reduce((s, r) => s + r.avg, 0) / Math.max(1, half);
        const last = rows.slice(half).reduce((s, r) => s + r.avg, 0) / Math.max(1, rows.length - half);
        const change = Math.round(((last - first) / Math.max(1, first)) * 100);
        const trend = Math.abs(change) < 5 ? labels.trend_flat : (change > 0 ? labels.trend_up : labels.trend_down).replace("{n}", Math.abs(change));
        stats.replaceChildren(
          stat(labels.avg, String(avg), "US AQI", levelOf(avg)),
          stat(labels.best, String(best.avg), fmtDay(best.date, true), levelOf(best.avg)),
          stat(labels.worst, String(worst.avg), fmtDay(worst.date, true), levelOf(worst.avg)),
          stat(trend, `${change > 0 ? "+" : ""}${change}%`, "", null),
        );
      } catch {
        /* history is extra; the page works without it */
      }
    }

    hist.querySelectorAll("[data-days]").forEach((b) =>
      b.addEventListener("click", () => {
        hist.querySelectorAll("[data-days]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
        load(Number(b.dataset.days));
      }),
    );
    whenExploring(() => load(7));
  }
})();
