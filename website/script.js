// Install tabs: swap the command shown in the hero.
document.querySelectorAll("[data-tabs]").forEach((box) => {
  const tabs = box.querySelectorAll('[role="tab"]');
  const code = box.querySelector("code");
  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      tabs.forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
      code.textContent = tab.dataset.cmd;
    });
  });
});

// Copy buttons.
document.querySelectorAll("[data-copy]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const text = document.querySelector(btn.dataset.copy).textContent;
    try {
      await navigator.clipboard.writeText(text);
      btn.textContent = "Copied";
      btn.classList.add("done");
    } catch {
      btn.textContent = "Press Ctrl+C";
    }
    setTimeout(() => {
      btn.textContent = "Copy";
      btn.classList.remove("done");
    }, 1600);
  });
});
