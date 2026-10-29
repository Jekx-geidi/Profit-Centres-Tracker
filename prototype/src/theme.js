// Run before the stylesheet so a saved dark preference is applied before first paint.
// Only this display preference is persisted; demonstration records stay in memory.
(() => {
  const key = "profit-centres-theme";
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  let preference = null;
  try {
    const saved = window.localStorage.getItem(key);
    if (saved === "light" || saved === "dark") preference = saved;
  } catch { /* Storage can be unavailable; the toggle still works in this tab. */ }

  function apply(theme) {
    document.documentElement.dataset.theme = theme;
    const button = document.querySelector('[data-action="toggle-theme"]');
    if (button) {
      button.setAttribute("aria-pressed", String(theme === "dark"));
      button.setAttribute("title", `Switch to ${theme === "dark" ? "light" : "dark"} mode`);
    }
  }

  apply(preference ?? (system.matches ? "dark" : "light"));
  system.addEventListener("change", () => {
    if (!preference) apply(system.matches ? "dark" : "light");
  });
  document.addEventListener("click", (event) => {
    if (!(event.target instanceof Element) || !event.target.closest('[data-action="toggle-theme"]')) return;
    preference = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    apply(preference);
    try { window.localStorage.setItem(key, preference); } catch { /* Keep the in-tab choice. */ }
  });
  window.addEventListener("storage", (event) => {
    if (event.key !== key && event.key !== null) return;
    preference = event.newValue === "dark" || event.newValue === "light" ? event.newValue : null;
    apply(preference ?? (system.matches ? "dark" : "light"));
  });
})();
