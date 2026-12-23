// Speech's section of the Setup page: the station's voice (chosen among the
// installed ones: the station's `voice` setting) and whether it is ready, TEST
// (says the greeting in this browser: the click is the gesture Chrome needs)
// and the station's quiet hours. In a page's SETTINGS drawer (options.owner):
// only that owner's announcements, the voice and the hours staying Setup's.

import { t, translator } from '/js/texts.js';
import * as announce from './announce-setup.js';
import { createJenny } from './jenny.js';
import { partsOf } from './message.js';
import { createPlayer } from './player.js';
import * as store from './prefs.js';
import { TONES } from './tones.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const hh = (h) => `${String(h).padStart(2, '0')}:00`;

export async function mount(root, options = {}) {
  const $ = (id) => root.querySelector(`#sp-set-${id}`);
  if (options.owner) root.classList.add('sp-set-only');
  const note = (text, cls = '') => { $('msg').textContent = text; $('msg').className = `sp-set-msg ${cls}`; };
  let player = null;
  const playerNow = () => {
    const Ctx = globalThis.AudioContext || globalThis.webkitAudioContext;
    // Jenny as for any announcement (2026-11-06: TEST spoke without her on .120).
    const jenny = player ? null : createJenny(() => store.load().jenny);
    player = player || createPlayer({ ctx: new Ctx(), tones: TONES,
      onSpeak: (part, s) => jenny.speak(part.text, s), onRest: () => jenny.rest() });
    player.unlock();
    return player;
  };

  let status = null;
  const read = async () => {
    try { status = await (await fetch('/api/speech/status', { cache: 'no-store' })).json(); } catch (_) { /* below */ }
    const ok = Boolean(status && status.available);
    $('voice').textContent = ok ? t('speech.setup.voice_ready', { name: status.voice, model: status.model })
      : t('speech.setup.voice_none');
    $('test').disabled = !ok;
    const voices = (status && status.voices) || [];
    $('pick').hidden = voices.length < 2;
    $('pick').replaceChildren(...voices.map((v) => new Option(`${v.name} (${v.lang.toUpperCase()})`, v.id, false, v.id === status.model)));
    return ok;
  };
  const ready = await read();
  // The station's voice: every screen speaks with it, in its language, from its next reload.
  $('pick').addEventListener('change', async () => {
    try {
      const r = await fetch('/api/station', { method: 'PUT', headers: HEADERS, body: JSON.stringify({ voice: $('pick').value }) });
      const d = await r.json();
      if (!d.ok) throw new Error(d.error);
      await read();
      note(t('speech.setup.saved'), 'ok');
    } catch (e) { note(e.message, 'err'); }
  });

  $('test').addEventListener('click', async () => {
    const say = await translator(String(status.model).slice(0, 2)).catch(() => t);
    note(t('speech.setup.testing'));
    await playerNow().announce(partsOf({ say: 'speech.say.greeting', tag: 'INTRO' }, say, { name: status.voice }));
    note('');
  });

  const hours = Array.from({ length: 24 }, (_, h) => `<option value="${h}">${hh(h)}</option>`).join('');
  $('from').innerHTML = hours;
  $('to').innerHTML = hours;
  try {
    const q = await (await fetch('/api/speech/settings', { cache: 'no-store' })).json();
    $('from').value = String(q.quiet_from);
    $('to').value = String(q.quiet_to);
  } catch (_) { /* the defaults show */ }
  $('save').addEventListener('click', async () => {
    try {
      const r = await fetch('/api/speech/settings', { method: 'PUT', headers: HEADERS,
        body: JSON.stringify({ quiet_from: Number($('from').value), quiet_to: Number($('to').value) }) });
      const d = await r.json();
      if (!d.ok) throw new Error(d.error);
      note(t('speech.setup.saved'), 'ok');
    } catch (e) { note(e.message, 'err'); }
  });
  // The announcements: with no voice their words can still be changed, not heard.
  const lang = ready ? String(status.model).slice(0, 2) : 'en';
  announce.mount($('ann'), { say: await translator(lang).catch(() => t), play: ready ? (parts) => playerNow().announce(parts) : null,
    owner: options.owner || null });
}
