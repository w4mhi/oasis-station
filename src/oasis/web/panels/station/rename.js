// RENAME in STATION (the maintainer, 2026-10-17: device management, not BENCH's):
// a kind whose catalogue entry says "rename" (an RTL-SDR) gets RENAME in its
// strip; the strip then says what stops for the write and asks for the new
// serial. Two dongles on one serial are no device: the idle strip names their
// sockets, a RENAME each. The kind's plugin serves /api/<plugin>/ports and
// /api/<plugin>/rename (core never names the plugin).
import { t } from '/js/texts.js';
import { getJson, sendJson } from '/layout/api.js';
import { SERIAL, portOf, twins } from './model.js';

export { renamer } from './model.js';

const state = { ports: [], sig: '' };

/** Read the plugin's dongles by socket again (on a device change); then redraw. */
export async function refresh(plugin, draw) {
  if (!plugin) { state.ports = []; return; }
  try {
    state.ports = (await getJson(`/api/${plugin}/ports`)).ports || [];
  } catch { state.ports = []; }
  const sig = JSON.stringify(state.ports);
  if (sig !== state.sig) { state.sig = sig; draw(); }
}

/** RENAME for a selected device: its pending rename, or nothing when it cannot be. */
export function offerFor(r, plugin) {
  const port = r && plugin && r.present ? portOf(state.ports, r.identity) : null;
  return port ? { kind: 'rename', plugin, device: r.id, port, serial: r.identity, value: '' } : null;
}

/** The idle strip's word on twins: [{text, pendings}] or []. */
export function twinsNotice(plugin) {
  if (!plugin) return [];
  return twins(state.ports).map((g) => ({
    text: t('station.view.twins', { n: g.ports.length, serial: g.serial, ports: g.ports.join(', ') }),
    pendings: g.ports.map((port) => ({ kind: 'rename', plugin, device: null, port, serial: g.serial, value: '' })),
  }));
}

/** The pending rename's strip. h: {msg, zone, btn, draw, done(text), error(text), feeds(device) -> names}. */
export function paint(strip, pd, h) {
  if (pd.busy) {                                 // the services held, the dongle written: seconds
    h.msg(strip, [[t('station.view.rename.writing', { port: pd.port }), 'st-ask']]);
    return;
  }
  const lines = pd.device
    ? [[t('station.view.rename.ask', { device: pd.name }), 'st-ask'],
      ...(h.feeds(pd.device).length ? [[t('station.view.rename.stops', { services: h.feeds(pd.device).join(', ') }), 'st-warn']] : []),
      [t('station.view.rename.replug')]]
    : [[t('station.view.rename.twin_ask', { port: pd.port }), 'st-ask']];
  h.msg(strip, lines);
  const input = Object.assign(document.createElement('input'), {
    type: 'text', maxLength: 16, spellcheck: false, value: pd.value, placeholder: pd.serial,
  });
  input.className = 'st-rename-in';
  input.setAttribute('aria-label', t('station.view.rename.new'));
  h.zone(strip, 'btns').append(input);
  h.btn(strip, 'station.view.btn.rename', 'ok', async () => {
    if (!SERIAL.test(pd.value)) return;
    pd.busy = true;
    h.draw();
    try {
      const out = await sendJson('POST', `/api/${pd.plugin}/rename`, { port: pd.port, serial: pd.value });
      h.done(t(out.carried ? 'station.view.rename.done_carried' : 'station.view.rename.done', { old: out.old, new: out.new }));
    } catch (err) { pd.busy = false; h.error(err.message); }
  });
  const go = h.zone(strip, 'btns').lastElementChild;
  go.disabled = !SERIAL.test(pd.value);
  input.addEventListener('input', () => {
    input.value = input.value.toUpperCase().replace(/[^A-Z0-9]/g, '');
    pd.value = input.value;
    go.disabled = !SERIAL.test(pd.value);
  });
  h.btn(strip, 'station.view.btn.cancel', 'cancel', () => h.cancel());
  if (pd.focused !== false) requestAnimationFrame(() => { input.focus(); input.setSelectionRange(input.value.length, input.value.length); });
}
