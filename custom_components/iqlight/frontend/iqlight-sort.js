/* IQLight 0.40.1 · sort room and mode cards by dragging their icon · zero dependencies */

/**
 * Drag a card by its icon (.card-drag, mouse and touch) and save the new order.
 * attr: attribute holding the ID of each card; message(ids, expected): WS call.
 */
export function bindCardDrag(panel, { attr, message, okText }) {
  const r = panel.shadowRoot;
  const grid = r.querySelector(`[${attr}]`)?.parentElement;
  if (!grid) return;
  const cardIds = () => [...grid.querySelectorAll(`:scope > [${attr}]`)].map((el) => el.getAttribute(attr));

  grid.querySelectorAll(".card-drag").forEach((handle) => {
    handle.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 || panel._cardDrag) return;
      const card = handle.closest(`[${attr}]`);
      if (!card) return;
      ev.preventDefault();
      const drag = {
        startX: ev.clientX,
        startY: ev.clientY,
        x: ev.clientX,
        y: ev.clientY,
        offX: 0,
        offY: 0,
        expected: cardIds(),
        active: false,
        ghost: null,
        raf: 0,
        scroller: panel._scrollParent(card),
      };
      panel._cardDrag = drag;
      // Listen on window: moving the card in the DOM drops pointer capture.
      const pid = ev.pointerId;

      const start = () => {
        drag.active = true;
        const rect = card.getBoundingClientRect();
        drag.offX = drag.startX - rect.left;
        drag.offY = drag.startY - rect.top;
        const ghost = card.cloneNode(true);
        ghost.classList.add("card-ghost");
        ghost.removeAttribute(attr);
        ghost.style.width = `${rect.width}px`;
        ghost.style.height = `${rect.height}px`;
        r.getElementById("iq-content").appendChild(ghost);
        drag.ghost = ghost;
        card.classList.add("dragging");
        navigator.vibrate?.(15);
        const tick = () => {
          const edge = 90;
          const h = window.innerHeight;
          const dy = drag.y < edge ? -(edge - drag.y) / 4 : drag.y > h - edge ? (drag.y - (h - edge)) / 4 : 0;
          if (dy) {
            drag.scroller.scrollBy(0, dy);
            place();
          }
          drag.raf = requestAnimationFrame(tick);
        };
        drag.raf = requestAnimationFrame(tick);
      };

      const place = () => {
        drag.ghost.style.transform = `translate(${drag.x - drag.offX}px, ${drag.y - drag.offY}px)`;
        const hit = r.elementFromPoint(drag.x, drag.y)?.closest?.(`[${attr}]`);
        if (!hit || hit === card || hit.parentElement !== grid) return;
        const rect = hit.getBoundingClientRect();
        const sameRow = Math.abs(rect.top - card.getBoundingClientRect().top) < rect.height / 2;
        const after = sameRow ? drag.x > rect.left + rect.width / 2 : drag.y > rect.top + rect.height / 2;
        const ref = after ? hit.nextElementSibling : hit;
        if (ref !== card && card.nextElementSibling !== ref) grid.insertBefore(card, ref);
      };

      const onMove = (e) => {
        if (e.pointerId !== pid) return;
        drag.x = e.clientX;
        drag.y = e.clientY;
        if (!drag.active) {
          if (Math.hypot(drag.x - drag.startX, drag.y - drag.startY) < 6) return;
          start();
        }
        e.preventDefault();
        place();
      };

      const finish = async (e) => {
        if (e.pointerId !== pid) return;
        window.removeEventListener("pointermove", onMove, { passive: false });
        window.removeEventListener("pointerup", finish);
        window.removeEventListener("pointercancel", finish);
        cancelAnimationFrame(drag.raf);
        drag.ghost?.remove();
        card.classList.remove("dragging");
        const ids = cardIds();
        const changed = drag.active && e.type === "pointerup" && ids.join("|") !== drag.expected.join("|");
        panel._cardDrag = null;
        if (!changed) {
          panel._render(); // also shows live pushes skipped while held
          return;
        }
        try {
          const res = await panel._hass.callWS(message(ids, drag.expected));
          panel._state = res.state;
          panel._showToast(okText);
        } catch (err) {
          panel._showToast(`Sortieren fehlgeschlagen: ${err?.message || err}`, true);
        }
      };

      window.addEventListener("pointermove", onMove, { passive: false });
      window.addEventListener("pointerup", finish);
      window.addEventListener("pointercancel", finish);
    });
    // Suppress the long-press context menu / text selection on touch devices.
    handle.addEventListener("contextmenu", (e) => e.preventDefault());
  });
}
