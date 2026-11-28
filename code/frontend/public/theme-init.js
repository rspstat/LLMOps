// Runs before the first paint (loaded from <head>) so the page never flashes the wrong theme.
// Mirrors resolveTheme() in src/theme.ts; src/theme.test.ts runs this file to keep them in sync.
(function () {
  var stored = null;
  try {
    stored = window.localStorage.getItem("llmops-theme");
  } catch (e) {
    // storage can be blocked (private windows, site data off): use the default
  }
  document.documentElement.setAttribute("data-theme", stored === "light" ? "light" : "dark");
})();
