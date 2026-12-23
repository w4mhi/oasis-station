// SOUND, the speech plugin's glyph in the clock's corner (it holds the hour bell):
// whether this screen speaks and what the clock does (prefs.js face(): crossed
// and dim when silent, a plain dim speaker when on with the bell off, a green
// bell for the chime, a green speaker with its waves for the chime and the
// time; amber while the browser holds the sound until a click), its drawer of choices,
// and the voice every speaker module talks through (manifest "speaks": each
// exports start(voice); voice.say(id, values) says one of its plugin's
// announcements (layout's "announcements": when, whether, which message), only if
// this screen speaks that kind now: SOUND on, the kind chosen, outside the quiet hours).
// Its message is its language key's text, sounds included (message.js).

import { t, translator } from '/js/texts.js';
import * as drawer from './drawer.js';
import { createJenny } from './jenny.js';
import { partsOf } from './message.js';
import { createPlayer } from './player.js';
import * as store from './prefs.js';
import { silenced } from './quiet.js';
import { TONES } from './tones.js';
import { startTurn } from './turn.js';
import * as en from './words-en.js';
import * as ro from './words-ro.js';

const WORDS = { en, ro };              // the voices' languages so far
const SPEAKER = '<path d="M2.5 6h2.5l3.5-3v10l-3.5-3h-2.5z" fill="currentColor" stroke="none"/>';
const GLYPH = {
  voice: `${SPEAKER}<path d="M10.8 5.6a3.2 3.2 0 0 1 0 4.8"/><path d="M12.6 3.8a5.8 5.8 0 0 1 0 8.4"/>`,
  quiet: SPEAKER,
  chime: '<path d="M4 11V7.4a4 4 0 0 1 8 0V11l1.3 1.6H2.7z"/><path d="M6.7 13.9a1.4 1.4 0 0 0 2.6 0"/><path d="M8 2.3v1.1"/>',
  mute: `${SPEAKER}<path d="m10.8 6.2 3.6 3.6m0-3.6-3.6 3.6"/>`,
};
const glyph = (body) => '<svg class="ico" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" fill="none" '
  + `stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
const TITLE = {
  on: 'speech.sound.title.on', wait: 'speech.sound.title.wait',
  off: 'speech.sound.title.off', none: 'speech.sound.title.none',
};
// While it speaks: what the clock does, by the face.
const FACE_TITLE = { voice: 'speech.sound.title.on', chime: 'speech.sound.title.chime', quiet: 'speech.sound.title.quiet' };

async function json(url) {
  const r = await fetch(url, { cache: 'no-store' });
  return r.json();
}

/** doc: the layout; listen_only: a page that does not speak (page-nav.js) shows the
 *  speaker and what another page says, and never holds the voice. */
export async function mount(slot, doc) {
  const speaks = !doc.listen_only;
  const prefs = store.load();
  const pill = document.createElement('button');
  pill.type = 'button';
  pill.className = 'sound-pill';
  slot.append(pill);

  const status = await json('/api/speech/status').catch(() => null);
  const quiet = await json('/api/speech/settings').catch(() => ({ quiet_from: 22, quiet_to: 7 }));
  const Ctx = globalThis.AudioContext || globalThis.webkitAudioContext;
  const jenny = createJenny(() => prefs.jenny);
  // What is being announced (a speaker's own name for it, null at the end), for the
  // page to mark while it is said: this document and the pages framed in it.
  const about = (subject) => {
    const tell = (d) => d.dispatchEvent(new CustomEvent('oasis:speaking', { detail: { subject: subject || null } }));
    tell(document);
    document.querySelectorAll('iframe').forEach((f) => { try { tell(f.contentDocument); } catch (_) { /* not ours */ } });
  };
  // One voice per browser (turn.js): this page sounds an announcement only while it
  // holds the turn; what another page says is shown here, not said again.
  let turn = null;
  const player = createPlayer({ ctx: new Ctx(), tones: TONES,
    onSpeak: (part, s) => { jenny.speak(part.text, s); about(part.subject); if (turn) turn.say(part.text, s, part.subject); },
    onRest: () => { jenny.rest(); about(null); if (turn) turn.rest(); },
    replay: () => { turn.beat(); return turn.mine(); } });
  const lang = String((status && status.model) || 'en').slice(0, 2);
  const say = status && status.available ? await translator(lang).catch(() => t) : t;
  const ready = () => Boolean(status && status.available);

  const state = () => {
    if (!ready()) return 'none';
    if (!prefs.on) return 'off';
    return player.unlocked() ? 'on' : 'wait';
  };
  const paint = () => {
    const s = state();
    const f = store.face(s, prefs.bell);
    pill.dataset.state = s;
    pill.dataset.face = f;
    pill.title = t(s === 'on' ? FACE_TITLE[f] : TITLE[s]);
    pill.setAttribute('aria-label', pill.title);
    // Redrawn only when the face changes: the first press after a reload unlocks the
    // sound, which repaints; a glyph replaced under the pointer loses that press's click.
    if (pill.dataset.drawn !== f) { pill.innerHTML = glyph(GLYPH[f]); pill.dataset.drawn = f; }
    drawer.refresh();
  };

  // The choices changed: here (the drawer), on this page (the kiosk's SATELLITES
  // mute) or in another tab of this browser. OFF anywhere is silence at once in
  // every tab, whichever of them holds the voice.
  const apply = () => { if (!prefs.on) player.stop(); if (!prefs.jenny) jenny.rest(); if (turn) turn.beat(); paint(); };
  const reread = () => { Object.assign(prefs, store.load()); apply(); };
  document.addEventListener('oasis:speech-prefs', reread);
  window.addEventListener('storage', (ev) => { if (store.changedElsewhere(ev)) reread(); });

  // Any click or key on the page is the gesture Chrome waits for.
  ['pointerdown', 'keydown'].forEach((type) => document.addEventListener(type, () => player.unlock(), true));
  player.onChange(paint);

  turn = startTurn({ able: () => speaks && ready() && prefs.on && player.unlocked(),
    onSpeak: (text, s, subject) => { jenny.speak(text, s); about(subject); }, onRest: () => { jenny.rest(); about(null); } });
  player.onChange(() => turn.beat());             // the click given, or taken back: able() changed
  // Held by the browser, this page keeps what it missed only while no other page speaks.
  const gate = (kind) => ready() && prefs.on && store.speaks(prefs, kind)
    && !silenced(new Date(), quiet, prefs.quiet_until) && (turn.mine() || (!player.unlocked() && turn.free()));
  const rules = new Map((doc.announcements || []).map((a) => [a.id, a]));
  const voiceFor = ({ plugin, kind }) => {
    const rule = (id) => rules.get(`${plugin}.${id}`) || null;
    const due = (id) => { const r = rule(id); return r && r.on && gate(kind) ? r : null; };
    return {
      t: say,
      words: WORDS[lang] || en,
      mode: () => prefs.bell,
      kiosk: Boolean(doc.kiosk),                     // the station's own screen: nobody there chooses (kiosk.js)
      rule,                                          // its times are its plugin's to read
      // subject: what it is about, for the page to mark while it is said (oasis:speaking).
      say: (id, vars, subject = null) => {
        const r = due(id);
        return r ? player.announce(partsOf(r, say, vars).map((p) => (p.text ? { ...p, subject } : p))) : null;
      },
      warm: (id, vars) => { const r = due(id); if (r) partsOf(r, say, vars).filter((p) => p.text).forEach((p) => player.warm(p)); },
    };
  };
  const speakers = doc.speakers || [];              // the drawer lists them on every page: the choices are the browser's
  if (speaks) speakers.forEach((s) => import(s.module).then((m) => m.start(voiceFor(s))).catch(() => {}));

  const drawerOpts = () => ({
    prefs, quiet, speakers, state, kiosk: Boolean(doc.kiosk),     // a kind's own words there (manifest kiosk_text), TEST
    test: () => player.announce(partsOf({ say: 'speech.say.greeting', tag: 'INTRO' }, say, { name: status && status.voice })),
    save: () => { store.save(prefs); apply(); },
  });
  // The kiosk: the key is a lamp in its bar; its control mode's SOUND card asks for the controls.
  if (doc.kiosk) {
    document.addEventListener('oasis:sound-host', (ev) => { ev.detail.taken = true; drawer.inline(ev.detail.host, drawerOpts()); });
  } else {
    pill.addEventListener('click', (ev) => { ev.stopPropagation(); drawer.toggle(pill, drawerOpts()); });
  }
  paint();
}
