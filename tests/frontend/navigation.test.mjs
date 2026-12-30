import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";
import { renderAppSwitch } from "../../custom_components/iqlight/frontend/iqlight-navigation.js";

// Enough DOM to check the real navigation events and node identity during loading.
function element(tagName) {
  return {
    tagName, dataset: {}, children: [], classList: { add() {} },
    addEventListener(name, fn) { this[name] = fn; },
    setAttribute(name, value) { this[name] = value; },
    replaceChildren(...children) { this.children = children; },
  };
}

const panels = { iqalarm: {}, iqhome: {}, iqlight: {}, unrelated: {} };

test("the first live message preserves the order, targets and focused buttons", (t) => {
  globalThis.document = { createElement: element };
  t.after(() => { delete globalThis.document; });
  for (const current of ["iqhome", "iqlight", "iqalarm"]) {
    const box = element("nav");
    const visits = [];
    const go = path => visits.push(path);
    renderAppSwitch(box, current, panels, undefined, go);
    const original = box.children;
    assert.deepEqual(original.map(el => el.dataset.appPath || "current"),
      ["iqhome", "iqlight", "iqalarm"].map(id => id === current ? "current" : "/" + id));
    assert.deepEqual(original.filter(el => el["aria-current"] === "page").map(el => el.tagName), ["span"]);
    const paths = { iqlight: "/iqlight", iqalarm: "/iqalarm", iqhome: "/iqhome" };
    renderAppSwitch(box, current, undefined, paths, go);
    assert.equal(box.children, original);
    assert.deepEqual(visits, []);
    for (const button of box.children) button.click?.();
    assert.deepEqual(visits, original.filter(el => el.tagName === "button").map(el => el.dataset.appPath));
  }
});

test("only installed companions are shown and a custom path wins", (t) => {
  globalThis.document = { createElement: element };
  t.after(() => { delete globalThis.document; });
  const box = element("nav");
  const visits = [];
  const go = path => visits.push(path);
  renderAppSwitch(box, "iqhome", { iqlight: {} }, { iqlight: "/licht" }, go);
  assert.equal(box.children.length, 2);
  box.children[1].click();
  assert.deepEqual(visits, ["/licht"]);
  renderAppSwitch(box, "iqhome", { iqhome: {} }, {}, go);
  assert.deepEqual(box.children, []);
});

// Regression: with top: 0 the bar slid under the phone's status bar on scroll.
test("the bar stays below the phone's status bar while scrolling", () => {
  const css = readFileSync(new URL("../../custom_components/iqlight/frontend/iqlight-panel.js", import.meta.url), "utf8");
  const rule = (selector) => css.split(`\n${selector} {`)[1].split("}")[0];
  assert.match(rule("#iq-nav"), /\btop: var\(--safe-area-inset-top, 0px\)/);
  assert.match(rule("#iq-nav::before"), /\bheight: var\(--safe-area-inset-top, 0px\)/);
});
