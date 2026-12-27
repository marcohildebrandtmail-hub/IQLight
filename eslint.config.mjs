// Finds names that do not exist, such as a forgotten import. `node --check` misses those.
const browser = [
  "cancelAnimationFrame",
  "clearInterval",
  "clearTimeout",
  "console",
  "CSS",
  "customElements",
  "CustomEvent",
  "document",
  "Event",
  "getComputedStyle",
  "HTMLElement",
  "navigator",
  "Option",
  "requestAnimationFrame",
  "setInterval",
  "setTimeout",
  "URL",
  "window",
];

export default [
  {
    languageOptions: { globals: Object.fromEntries(browser.map((name) => [name, "readonly"])) },
    rules: { "no-undef": "error" },
  },
];
