// Crosshair + tooltip for the server-rendered PM2.5 chart.
// Enhancement only: every value is also in the chart's table view. Text is set with
// textContent (never innerHTML). Works with pointer and keyboard (left/right arrows).
(() => {
  "use strict";

  document.querySelectorAll("[data-chart-plot]").forEach((plot) => {
    let points;
    try {
      points = JSON.parse(plot.dataset.points || "[]");
    } catch {
      return;
    }
    if (points.length < 2) return;

    const crosshair = plot.querySelector("[data-crosshair]");
    const tooltip = plot.querySelector("[data-tooltip]");
    const live = plot.querySelector("[data-tt-live]");
    const field = (name) => plot.querySelector(`[data-tt-${name}]`);
    const last = points.length - 1;
    let index = 0;

    const show = (i, announce) => {
      index = Math.max(0, Math.min(last, i));
      const p = points[index];
      const pct = (index / last) * 100;
      crosshair.style.left = `${pct}%`;
      crosshair.hidden = false;
      field("value").textContent = `${p.v} µg/m³`;
      field("time").textContent = p.t;
      field("category").textContent = p.c;
      tooltip.hidden = false;
      // Keep the tooltip inside the plot: flip to the left of the crosshair past halfway.
      const flip = pct > 55;
      tooltip.style.left = flip ? "" : `calc(${pct}% + 8px)`;
      tooltip.style.right = flip ? `calc(${100 - pct}% + 8px)` : "";
      if (announce) live.textContent = `${p.t}: ${p.v} µg/m³, ${p.c}`;
    };

    const hide = () => {
      crosshair.hidden = true;
      tooltip.hidden = true;
    };

    plot.addEventListener("pointermove", (event) => {
      const rect = plot.getBoundingClientRect();
      show(Math.round(((event.clientX - rect.left) / rect.width) * last), false);
    });
    plot.addEventListener("pointerleave", hide);
    plot.addEventListener("focus", () => show(index, true));
    plot.addEventListener("blur", hide);
    plot.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1, Home: -Infinity, End: Infinity }[event.key];
      if (step === undefined) return;
      event.preventDefault();
      show(Number.isFinite(step) ? index + step : step > 0 ? last : 0, true);
    });
  });
})();
