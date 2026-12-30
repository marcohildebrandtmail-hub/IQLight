// The same module ships in IQHome, IQLight and IQAlarm. Each works on its own.
// HA already positions the panel below the system status bar.
export const NAV_CSS = `
#iq-nav { container: iq-nav / inline-size; }
.ha-nav {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  align-items: center;
  column-gap: 8px;
  max-width: 1200px;
  min-height: 68px;
  margin: 0 auto;
  padding-inline: clamp(12px, 3cqi, 30px);
  font: 14px/1.45 var(--paper-font-body1_-_font-family, system-ui, sans-serif);
}
.ha-nav-start, .ha-nav-end {
  display: flex;
  align-items: center;
  gap: 10px;
  white-space: nowrap;
}
.ha-nav-end { grid-column: 3; justify-content: flex-end; }
.ha-nav-title { font-size: 22px; line-height: 1.2; letter-spacing: -.7px; font-weight: 700; }
.ha-nav-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 40px;
  height: 40px;
  min-height: 40px;
  padding: 0;
  border: none;
  background: transparent;
  border-radius: 10px;
  color: var(--iq-muted);
}
.ha-nav-btn:hover { background: var(--iq-soft, var(--primary-background-color, #f3f6fa)); }
.iq-app-switch {
  grid-column: 2;
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: 96px;
  gap: 2px;
  padding: 3px;
  border-radius: 12px;
  background: var(--iq-soft, var(--primary-background-color, #f3f6fa));
  border: 1px solid var(--iq-line, var(--iq-border));
}
.iq-app-switch:empty { display: none; }
.iq-app-pill {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-height: 36px;
  padding: 0;
  border: 0;
  border-radius: 9px;
  background: transparent;
  color: var(--iq-muted);
  font: 600 12.5px/1.2 var(--paper-font-body1_-_font-family, system-ui, sans-serif);
  white-space: nowrap;
}
.iq-app-pill ha-icon { --mdc-icon-size: 16px; width: 16px; height: 16px; flex: none; }
.iq-app-pill:hover { color: var(--iq-ink, var(--primary-text-color)); background: var(--iq-surface); }
.iq-app-pill.active { background: var(--iq-primary, var(--iq-accent)); color: #fff; }
.iq-app-pill .app-short { display: none; }
@container iq-nav (max-width: 879px) {
  .ha-nav { min-height: 58px; padding-inline: 8px; column-gap: 6px; }
  .ha-nav-start, .ha-nav-end { gap: 6px; }
  .ha-nav-title { font-size: 19px; }
  .ha-nav .iq-logo { width: 30px; height: 30px; border-radius: 9px; }
  .ha-nav .iq-logo ha-icon { --mdc-icon-size: 21px; }
  .iq-app-switch { grid-auto-columns: 68px; }
  .iq-app-pill { font-size: 12px; }
  .iq-app-pill .app-long { display: none; }
  .iq-app-pill .app-short { display: inline; }
}
@container iq-nav (max-width: 579px) {
  .ha-nav:has(.iq-app-pill) .ha-nav-title { display: none; }
}
@container iq-nav (max-width: 439px) {
  .ha-nav { padding-inline: 4px; column-gap: 4px; }
  .ha-nav-start, .ha-nav-end { gap: 4px; }
  /* Leave 44px for the master switch and 40px for the dashboard on either side. */
  .iq-app-switch { grid-auto-columns: min(66px, (100cqi - 204px) / 3); }
}
@container iq-nav (max-width: 399px) {
  .iq-app-pill ha-icon { display: none; }
}
@container iq-nav (max-width: 347px) {
  .ha-nav { padding-inline: 2px; column-gap: 2px; }
  .ha-nav-end { gap: 2px; }
  .iq-app-switch { grid-auto-columns: 44px; padding: 2px; gap: 1px; }
}
@container iq-nav (max-width: 319px) {
  .ha-nav { grid-template-columns: 1fr auto; }
  .ha-nav-end { grid-column: 2; grid-row: 1; }
  .iq-app-switch { grid-column: 1 / -1; justify-self: center; margin-bottom: 6px; }
}
`;

const APPS = [
  ["iqhome", "IQHome", "Home", "mdi:home-heart"],
  ["iqlight", "IQLight", "Licht", "mdi:lightbulb-group"],
  ["iqalarm", "IQAlarm", "Alarm", "mdi:shield-check"],
];

// HA knows the registered panels before the first live message arrives.
// Keep the buttons (and focus) when the message confirms the same paths.
export function renderAppSwitch(box, current, panels, paths, navigate) {
  if (!box) return;
  const apps = [];
  for (const [id, name, short, icon] of APPS) {
    const path = id === current ? "" : paths?.[id] || (panels?.[id] ? `/${id}` : "");
    if (path || id === current) apps.push({ id, name, short, icon, path });
  }
  const signature = JSON.stringify(apps.map(({ id, path }) => [id, path]));
  if (box.dataset.sig === signature) return;
  box.dataset.sig = signature;
  if (apps.length < 2) {
    box.replaceChildren();
    return;
  }
  box.replaceChildren(...apps.map(({ name, short, icon, path }) => {
    const item = document.createElement(path ? "button" : "span");
    item.className = "iq-app-pill";
    if (path) {
      item.type = "button";
      item.title = `Zu ${name} wechseln`;
      item.dataset.appPath = path;
      item.addEventListener("click", () => navigate(path));
    } else {
      item.classList.add("active");
      item.setAttribute("aria-current", "page");
    }
    item.innerHTML = `<ha-icon icon="${icon}" aria-hidden="true"></ha-icon><span class="app-long">${name}</span><span class="app-short">${short}</span>`;
    return item;
  }));
}
