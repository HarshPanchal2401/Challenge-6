// Community toolkits: copy a template, or save it as a text file to print or share.
(() => {
  "use strict";

  document.querySelectorAll("[data-kit]").forEach((kit) => {
    const text = () => kit.querySelector("[data-kit-text]").textContent;
    kit.querySelector("[data-copy]")?.addEventListener("click", async () => {
      const label = kit.querySelector("[data-copy-label]");
      try {
        await navigator.clipboard.writeText(text());
        label.textContent = label.dataset.done;
        window.ClearAir?.notify?.(label.dataset.done);
      } catch {
        /* clipboard blocked: the text is visible and selectable */
      }
    });
    kit.querySelector("[data-print]")?.addEventListener("click", () => {
      kit.open = true;
      window.print();
    });
    kit.querySelector("[data-download]")?.addEventListener("click", (e) => {
      const url = URL.createObjectURL(new Blob([text()], { type: "text/plain;charset=utf-8" }));
      const a = Object.assign(document.createElement("a"), { href: url, download: e.currentTarget.dataset.download });
      document.body.append(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });
  });
})();
