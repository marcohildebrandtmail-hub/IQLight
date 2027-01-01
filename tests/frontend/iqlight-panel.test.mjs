import assert from "node:assert/strict";
import test from "node:test";

const elements = new Map();
globalThis.HTMLElement = class {};
globalThis.customElements = {
  define: (tag, element) => elements.set(tag, element),
  get: (tag) => elements.get(tag),
};
await import("../../custom_components/iqlight/frontend/iqlight-panel.js");
const panelPrototype = Object.getPrototypeOf(elements.get("iqlight-panel").prototype);

const pendingTimers = () => new Promise((resolve) => setTimeout(resolve, 0));

function panelWithSelect(tab, editRoom = null) {
  let blur;
  const select = {
    tagName: "SELECT",
    value: "switch.garage_led_controller",
    addEventListener(type, handler) {
      if (type === "blur") blur = handler;
    },
  };
  const panel = Object.assign(Object.create(panelPrototype), {
    _tab: tab,
    _editRoom: editRoom,
    _deferredRender: null,
    shadowRoot: { activeElement: select },
    renders: 0,
    navUpdates: 0,
    _render() {
      this.renders++;
      this._deferredRender = null;
      select.value = "";
    },
    _renderNav() { this.navUpdates++; },
  });
  return { panel, select, blur: () => blur?.() };
}

test("a live update between selecting power equipment and clicking add keeps the selection", async () => {
  const { panel, select, blur } = panelWithSelect("rooms", { power_switches: [] });
  panel._renderUnlessTyping();
  blur();
  panel.shadowRoot.activeElement = { tagName: "BUTTON" };
  panel._renderUnlessTyping();
  await pendingTimers();
  assert.equal(panel.renders, 0);
  assert.equal(panel.navUpdates, 2);
  assert.equal(select.value, "switch.garage_led_controller");

  panel._editRoom = null;
  panel._renderUnlessTyping();
  assert.equal(panel.renders, 1);
});

test("a pending live render does not redraw a room form already opened by a click", async () => {
  const { panel, blur } = panelWithSelect("editor");
  panel._renderUnlessTyping();
  blur();
  panel._tab = "rooms";
  panel._editRoom = {};
  panel.shadowRoot.activeElement = null;
  panel._render();
  await pendingTimers();
  assert.equal(panel.renders, 1);
});
