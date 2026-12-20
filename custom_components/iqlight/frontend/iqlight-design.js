/* Shared by the sidebar and the Lovelace card. Use the actual HA theme
 * surfaces, including when HA's dark mode differs from the device setting. */
export const DESIGN_CSS = `
:host {
  --iq-surface: var(--card-background-color, #fff);
  --iq-ink: color-mix(in srgb, var(--primary-text-color, #142034) 86%, #244363);
  --iq-muted: color-mix(in srgb, var(--iq-ink) 70%, var(--iq-surface));
  --iq-line: color-mix(in srgb, var(--iq-ink) 13%, var(--iq-surface));
  --iq-soft: color-mix(in srgb, var(--iq-ink) 5%, var(--iq-surface));
  --iq-primary: #087c74;
  --iq-link: color-mix(in srgb, #00a999 55%, var(--iq-ink));
  --iq-tint: color-mix(in srgb, #00b8a5 10%, var(--iq-surface));
  --iq-danger: color-mix(in srgb, #f3414d 63%, var(--iq-ink));
  --iq-shadow: 0 2px 5px #0e223308, 0 6px 18px #0e223304;
  color: var(--iq-ink);
  overflow-wrap: anywhere;
}
*, *::before, *::after { box-sizing: border-box; }
button, input, select, textarea { font: inherit; color: inherit; min-width: 0; }
button, summary { cursor: pointer; -webkit-tap-highlight-color: transparent; }
button:disabled { cursor: not-allowed; opacity: .55; }
:focus-visible { outline: 3px solid #179fbb; outline-offset: 2px; }
ha-icon { --mdc-icon-size: 19px; flex: none; }
.iq-logo, .iq-icon {
  display: inline-grid;
  place-items: center;
  flex: none;
  width: 44px;
  height: 44px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--accent) 13%, var(--iq-surface));
  color: color-mix(in srgb, var(--accent) 76%, var(--iq-ink));
}
.iq-icon ha-icon { --mdc-icon-size: 25px; }
.iq-logo {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  background: linear-gradient(145deg,#11a596,#066860);
  color: white;
}
.iq-logo ha-icon { --mdc-icon-size: 24px; }
.master-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  border: 0;
  background: none;
  color: var(--iq-ink);
  font-weight: 500;
  font-size: 14px;
  padding: 0;
  min-height: 44px;
  border-radius: 8px;
  flex: none;
}
.master-btn::after {
  content: "";
  width: 44px;
  height: 26px;
  border-radius: 30px;
  background: radial-gradient(circle at 13px 50%, white 9px, transparent 10px), #77828f;
}
.master-btn[aria-checked="true"]::after {
  background: radial-gradient(circle at 31px 50%, white 9px, transparent 10px), var(--iq-primary);
}
.room-switch {
  border-radius: 10px;
  border: 1px solid var(--iq-line);
  background: var(--iq-surface);
  color: var(--iq-muted);
  font-size: 13px;
  font-weight: 500;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  min-height: 36px;
}
.room-switch.on {
  color: var(--iq-link);
  background: var(--iq-tint);
  border-color: currentColor;
}
@media (prefers-reduced-motion: no-preference) {
  button, summary { transition: background-color .16s, color .16s, border-color .16s; }
  button:active:not(:disabled) { transform: translateY(1px); }
}
`;

export const LOGO = '<span class="iq-logo" aria-hidden="true"><ha-icon icon="mdi:lightbulb-on-outline"></ha-icon></span>';

export function masterSwitch(id, enabled) {
  return `<button id="${id}" class="master-btn" role="switch" aria-checked="${enabled}" aria-label="Hauptschalter" title="IQLight Hauptschalter"><span>Hauptschalter</span></button>`;
}
