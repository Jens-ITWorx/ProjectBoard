// Runs before the app and fetches the texts of the language on screen together with it instead of after it; the other
// language follows when the browser is idle. The build puts both file names on this script's tag (vite.config.ts).
// The choice is the same as in src/i18n (detectLanguage); src/i18n/preload.test.ts compares the two.
(() => {
  const files = document.currentScript.dataset;
  let stored = null;
  try {
    stored = localStorage.getItem("pref:lang");
  } catch {
    // Storage blocked: the browser's language decides.
  }
  const dutch = stored === "nl" || (stored !== "en" && navigator.languages.some(l => l.toLowerCase().startsWith("nl")));
  const add = (rel, href) => {
    if (href) document.head.append(Object.assign(document.createElement("link"), {rel, href}));
  };
  add("modulepreload", dutch ? files.nl : files.en);
  add("prefetch", dutch ? files.en : files.nl);
})();
