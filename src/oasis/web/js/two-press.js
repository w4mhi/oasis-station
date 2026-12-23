// A press that must be made twice: STOP on a service. The first arms the
// button (its word becomes the question), the second within ARM_MS confirms;
// left alone it goes back. No dialog: the kiosk is a touch screen, and a
// dialog blocks the page's stream. The armed time is kept on the button, so
// whoever repaints it can leave an armed one alone (isArmed).

export const ARM_MS = 4000;

export function isArmed(button, now = Date.now()) {
  const at = Number(button.dataset.armed);
  return at > 0 && now - at <= ARM_MS;
}

/** True when this press confirms (the button gets its word back at once).
 *  Otherwise the button is armed, reads ask, and restore() runs once the time
 *  is up with no second press. */
export function confirmPress(button, ask, restore, { now = Date.now, later = setTimeout } = {}) {
  if (isArmed(button, now())) {
    delete button.dataset.armed;
    restore();             // it read CONFIRM until the page redrew it (2026-10-23)
    return true;
  }
  button.dataset.armed = String(now());
  button.textContent = ask;
  later(() => {
    if (button.dataset.armed && !isArmed(button, now())) { delete button.dataset.armed; restore(); }
  }, ARM_MS + 50);
  return false;
}
