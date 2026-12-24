// RADIO SETUP's rules, kept apart from the page so they can be tested (tests/js/cat-setup-model.test.mjs).

export const BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200];
export const SERIALS = ['8N1', '8N2', '7E1', '7E2', '7O1', '7O2', '8E1', '8O1'];
export const SHOWN = 200;                 // rows in the radio list at once: type to narrow

/** The radios whose maker, model or Hamlib number hold every word typed, by maker then model. */
export function findRigs(rigs, query) {
  const words = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
  return (rigs || [])
    .filter((r) => words.every((w) => `${r.mfg} ${r.model} ${r.rig}`.toLowerCase().includes(w)))
    .sort((a, b) => a.mfg.localeCompare(b.mfg) || a.model.localeCompare(b.model))
    .slice(0, SHOWN);
}

/** The ports, plugged in first (connected ones before those), the unplugged last. */
export function orderPorts(ports) {
  const rank = (p) => (p.present ? 0 : 2) + (p.connected ? 0 : 1);
  return [...(ports || [])].sort((a, b) => rank(a) - rank(b));
}

/** The port to open on: the one asked for, else the one shown, else the first plugged in. */
export function pickPort(ports, asked, shown) {
  const has = (d) => d && ports.some((p) => p.device === d);
  if (has(asked)) return asked;
  if (has(shown)) return shown;
  return ports.length ? (ports.find((p) => p.present) || ports[0]).device : null;
}

export const rigName = (r) => (r ? `${r.mfg} ${r.model}`.trim() : '');

/** PTT choices: with no radio chosen only the interface's own lines, or VOX. */
export const pttChoices = (rig) => (rig ? ['cat', 'rts', 'dtr', 'vox'] : ['rts', 'dtr', 'vox']);

/** A newly chosen radio's serial settings, from Hamlib's word on it; PTT kept where it still applies. */
export function forRig(was, rig, caps) {
  const c = caps || {};
  const ptt = pttChoices(rig).includes(was.ptt) ? was.ptt : pttChoices(rig)[0];
  return { ...was, rig, baud: BAUDS.includes(c.baud) ? c.baud : was.baud, serial: SERIALS.includes(c.serial) ? c.serial : '8N1',
    handshake: c.handshake === 'hardware' ? 'hardware' : 'none', civ: '', ptt };
}

/** What stops a SAVE or a TEST (a text key), or null. */
export function problem(s) {
  if (s.ptt === 'rts' && s.handshake === 'hardware') return 'cat.setup.rts_handshake';
  if (s.civ && !/^0x[0-9A-Fa-f]{2}$/.test(s.civ)) return 'cat.setup.civ_bad';
  if (!s.rig && s.ptt === 'cat') return 'cat.setup.cat_needs_rig';
  return null;
}

export const same = (a, b) => !!a && !!b && ['rig', 'baud', 'serial', 'handshake', 'civ', 'ptt'].every((k) => a[k] === b[k]);

/** The three buttons, each one job. CONNECT puts the form on the port and connects it (APPLY
 *  when it is connected and the form differs: CAT restarts); TEST asks the radio; SAVE keeps it
 *  in MY RADIOS, only after a TEST that answered with exactly these settings.
 *  saved: what the port holds; passed: the settings of the last TEST that answered.
 *  kiss: the cable is a KISS radio's (STATION): CAT stays off it. */
export function buttons({ form, saved, connected, passed, kiss = false }) {
  const f = form || {}, bad = kiss || !!problem(f), changed = !same(f, saved);
  return {
    connect: { label: connected && changed ? 'apply' : 'connect', enabled: !bad && (connected ? changed : f.rig > 0) },
    test: f.rig > 0 && !bad,
    save: f.rig > 0 && !bad && same(f, passed),
  };
}
