// The RMS gateway beside Pat on a CAT radio (the cat plugin's gateway.py): while
// WINLINK is shown on such a radio, that radio's oasis-cat stream (:8094 + slot, read by the
// browser as RADIO reads it) says whether the gateway listens there and whether
// it has a session; then Pat cannot retune the radio (oasis-cat refuses it).

const PORT = 8094;              // slot 0's oasis-cat; the radio in slot n is on PORT + n
let source = null, open = null;

/** Follow the radio's oasis-cat while on; onChange({listening, busy, rest_hz}) or null. */
export function follow(on, onChange, slot = 0) {
  if (!on || (source && open !== slot)) {
    if (source) { source.close(); source = null; onChange(null); }
    if (!on) return;
  }
  if (source) return;
  open = slot;
  source = new EventSource(`${location.protocol}//${location.hostname}:${PORT + slot}/events`);
  source.onmessage = (e) => {
    let ev;
    try { ev = JSON.parse(e.data); } catch { return; }
    if (ev.radio && 'gateway' in ev.radio) onChange(ev.radio.gateway || null);
  };
  source.onerror = () => onChange(null);        // oasis-cat not running: it redials
}

/** [word key, tip key, class] for the bar's GATEWAY cell, or null to hide it. */
export function gatewayView(gw) {
  if (!gw || !gw.listening) return null;
  return gw.busy ? ['winlink.gw.busy', 'winlink.gw.busy_tip', 'warn'] : ['winlink.gw.listening', 'winlink.gw.listening_tip', 'up'];
}
