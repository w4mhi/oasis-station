// Control mode (specs/2026-10-29-kiosk-control-mode-spec.md): the opener turns cards into
// keys; a second press, or 15 s without a touch, turns them back.
export const IDLE_MS = 15000;

export function createControl(onChange) {
  let open = false;
  let last = 0;
  const set = (on, now) => {
    last = now;
    if (on === open) return;
    open = on;
    onChange(open);
  };
  return {
    get open() { return open; },
    toggle(now) { set(!open, now); },
    touch(now) { if (open) last = now; },
    close(now) { set(false, now); },
    tick(now) { if (open && now - last >= IDLE_MS) set(false, now); },
  };
}
