// RADIO: the station's radios (the cat plugin), the mock-up of 2026-10-18. A strip
// per radio connected to CAT in STATION, the chosen one's cards below; what a radio
// lacks (its cat.json model) dimmed, never hidden. Each radio's state comes straight
// from its own oasis-cat (link.js); every change goes through oasis-web. Nothing here
// keys a radio: Winlink and the RMS gateway are the only ones that transmit.
import * as accessCell from '/js/access-cell.js';
import { subscribe } from '/js/events.js';
import { ask } from '/js/panel-ask.js';
import { confirmPress } from '/js/two-press.js';
import { apply, serviceName, t } from '/js/texts.js';
import { keepWidest } from '/js/widest.js';
import * as M from './model.js';
import * as link from './link.js';
import * as dial from './dial.js';
import * as setup from './setup.js';
import * as chirp from '/js/chirp.js';
import * as formBackup from '/js/form-backup.js';
import { stampedName } from '/js/stamped.js';

const OWNER = 'radio';                          // this panel's name to the station's player
const PENDING_MS = 3000;
const STATE_CLASS = { active: 'up', noanswer: 'warn', waiting: '', stopped: '', nodevice: '', audio_only: '' };
const SVC_TEXT = { active: 'station.view.state.active', stopped: 'station.view.state.stopped', no_device: 'station.view.state.no_device',
  not_installed: 'station.view.state.not_installed', unknown: 'station.view.state.unknown', paused: 'station.view.state.paused',
  waiting: 'station.view.state.waiting', renaming: 'station.view.state.renaming',
  updating: 'station.view.state.updating', starting: 'station.view.state.starting',
  retrying: 'station.view.state.retrying', silent: 'cat.radio.svc.silent' };
const SVC_CLASS = { active: 'up', silent: 'warn', waiting: 'warn', paused: 'warn', retrying: 'warn', stopped: '', no_device: '' };
const STATE_TEXT = { active: 'cat.radio.state.active', noanswer: 'cat.radio.state.noanswer',
  waiting: 'cat.radio.state.waiting', stopped: 'cat.radio.state.stopped', nodevice: 'cat.radio.state.nodevice',
  audio_only: 'cat.radio.state.audio_only' };
const HOLDER = { free: 'cat.radio.holder.free', winlink: 'cat.radio.holder.winlink', gateway: 'cat.radio.holder.gateway',
  satellites: 'cat.radio.holder.satellites' };
const WHY = { free: 'cat.radio.why.free', winlink: 'cat.radio.why.winlink', gateway: 'cat.radio.why.gateway' };
const GPS_BOX = { active: ['up', 'cat.radio.gps_active'], searching: ['warn', 'cat.radio.gps_searching'], off: ['', 'cat.radio.gps_off'] };

const read = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch { return d; } };
const write = (k, v) => { try { localStorage.setItem(k, String(v)); } catch { /* a private window */ } };

const s = {
  radios: [], services: [], kinds: {}, link: {}, sel: read('oasis_radio_sel', ''), mems: [], find: '', plan: null, gps: null,
  vol: Number(read('oasis_radio_volume', 70)), listening: false, shown: false, place: Number(read('oasis_radio_place', 3)),
  txSince: {}, sent: {}, want: {}, wantTo: {}, ids: '', offer: null,   // offer: the radio offered a DISCONNECT
};
let root = null, side = null, tick = null, tuneTimer = null;
const $ = (id) => (root && root.querySelector(`#${id}`)) || document.getElementById(id);
const A = () => window.OasisStationAudio;

function script(src) {
  return new Promise((resolve) => {
    const el = document.createElement('script');
    el.src = src; el.onload = resolve; el.onerror = resolve;       // a missing helper: that part only goes
    document.head.append(el);
  });
}

// -- the radios ---------------------------------------------------------------------------
const svcOf = (r) => (r ? s.services.find((x) => x.id === `cat@${r.device}`) || null : null);
const linkOf = (r) => (r ? s.link[r.device] || null : null);
const R = (r) => (linkOf(r) || {}).radio || {};
const answering = (r) => !!(linkOf(r) && linkOf(r).answering);
// A radio that is not there (NO DEVICE) is drawn dim and cannot be chosen.
const absent = (r) => M.state(r, svcOf(r), linkOf(r)) === 'nodevice';
const radio = () => s.radios.find((r) => r.device === M.pick(s.radios, s.sel, absent)) || null;
function hz(r) {
  if (!r) return 0;
  if (s.want[r.device] && Date.now() < s.wantTo[r.device]) return s.want[r.device];
  return R(r).freq_hz || 0;
}

async function loadRadios() {
  s.radios = await link.radios();
  if (!s.radios.some((r) => r.device === s.sel) && s.radios.length) s.sel = s.radios[0].device;
  link.follow(s.radios, onState);
  paint();
}

function onState(device, state) {
  s.link[device] = state;
  const r = state.radio || {};
  if (r.ptt && !s.txSince[device]) s.txSince[device] = Date.now();
  if (!r.ptt) delete s.txSince[device];
  if (s.want[device] && Math.abs((r.freq_hz || 0) - s.want[device]) < 1) delete s.want[device];
  paint();
}

function adopt(device, reply) {
  if (reply && reply.radio && s.link[device]) Object.assign(s.link[device].radio, reply.radio);
  if (reply && !reply.ok) note(reply.error || t('cat.radio.refused'));
  paint();
}
const send = (op, args) => { const r = radio(); if (r) link.control(r.device, op, args).then((x) => adopt(r.device, x)); };
function sendSet(op, args, kept) {           // what OASIS sent, for a radio that cannot read it back
  const r = radio();
  if (!r) return;
  s.sent[r.device] = { ...(s.sent[r.device] || {}), ...kept };
  send(op, args);
}

let noteTimer = null;
function note(text) {
  const el = $('rd-tune-hint');
  if (!el) return;
  el.textContent = text;
  el.classList.add('rd-lock-word');
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => { el.classList.remove('rd-lock-word'); paintTune(); }, 4000);
}

// -- painting -------------------------------------------------------------------------------
function paint() {
  if (!root) return;
  const r = radio();
  $('rd-none').hidden = s.radios.length > 0;
  paintStrips();
  paintOffer();
  paintBar(r);
  paintTune(r);
  paintMeters(r);
  paintMode(r);
  paintRepeater(r);
  paintLevels(r);
  paintTransmit(r);
  paintAudio(r);
  paintServices(r);
  paintHold(r);
  paintFacts(r);
  paintMemories(r);
}

function box(el, word, cls) {
  el.className = `${el.className.split(' ').filter((c) => !['up', 'warn', 'down'].includes(c)).join(' ')} ${cls || ''}`.trim();
  el.textContent = word;
}

function stateWord(r) {
  const w = M.state(r, svcOf(r), linkOf(r));
  return [t(STATE_TEXT[w]), STATE_CLASS[w] || ''];
}

function paintOffer() {
  const r = s.radios.find((x) => x.device === s.offer);
  if (!r) s.offer = null;
  $('rd-offer').hidden = !r;
  if (r) $('rd-offer-q').textContent = t('cat.radio.disconnect_q', { name: r.label || r.name || r.device });
}

async function disconnect(b) {
  const device = s.offer;
  if (!device || !confirmPress(b, t('cat.radio.confirm'), () => { b.textContent = t('cat.radio.disconnect'); })) return;
  if (device === (radio() || {}).device) stopListening();
  const reply = await link.disconnect(device);
  if (!reply.ok) { note(reply.error || t('cat.radio.refused')); return; }
  s.offer = null;
  paint();                                     // hardware.services follows: the strip goes
}

function paintStrips() {
  const el = $('rd-strips');
  el.replaceChildren(...s.radios.map((r) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = `con-card rd-strip${r.device === (radio() || {}).device ? ' on' : ''}`;
    b.dataset.radio = r.device;
    if (absent(r)) b.classList.add('gone');                  // NO DEVICE: not chosen, only disconnected
    const v = R(r), [word, cls] = stateWord(r), h = M.holder(v);
    const left = document.createElement('span');
    left.className = 'rd-st-l';
    left.append(Object.assign(document.createElement('b'), { textContent: r.label || r.name || r.device }),
      Object.assign(document.createElement('span'), { className: 'rd-hint', textContent: t(M.hasCat(r) ? 'cat.radio.via_cat' : 'cat.radio.via_audio') }));
    const f = document.createElement('span');
    f.className = 'rd-st-f';
    if (answering(r) && v.freq_hz) {
      f.append(document.createTextNode(`${M.mhz(v.freq_hz)} `),
        Object.assign(document.createElement('span'), { className: 'u', textContent: `${t('cat.radio.mhz_unit')} ${v.mode || ''}` }));
    } else {
      f.append(Object.assign(document.createElement('span'), { className: 'rd-dim', textContent: word }));
    }
    const right = document.createElement('span');
    right.className = 'rd-st-r';
    right.append(Object.assign(document.createElement('span'), { className: `con-badge con-box rd-state ${cls}`.trim(), textContent: word }),
      Object.assign(document.createElement('span'), { className: `con-badge con-box rd-ptt ${M.pttView(answering(r), v.ptt)[1]}`.trim(),
        textContent: t(M.pttView(answering(r), v.ptt)[0]) }));
    const foot = Object.assign(document.createElement('span'), { className: 'rd-st-h rd-hint',
      textContent: t(HOLDER[h.who]) });
    b.append(left, f, right, foot);
    return b;
  }));
}

function paintBar(r) {
  const v = R(r), on = answering(r);
  const [word, cls] = r ? stateWord(r) : [t('cat.radio.state.nodevice'), ''];
  box($('rd-state'), word, cls);
  const h = M.holder(v), held = $('rd-holder'), opens = h.who === 'winlink' || h.who === 'gateway';
  box(held, t(HOLDER[h.who]), h.who !== 'free' ? 'warn' : '');
  // Held by Winlink or its gateway: a box, because a press lists the stations; free or satellites, a lamp like every state.
  held.classList.toggle('rd-opens', opens);
  held.classList.toggle('con-press', opens);
  held.classList.toggle('con-box', !opens);
  held.tabIndex = opens ? 0 : -1;
  held.setAttribute('role', opens ? 'link' : 'status');
  held.title = opens ? t('cat.radio.calls.tip') : '';
  if (!opens) $('rd-calls').hidden = true;
  const [pttWord, pttCls] = M.pttView(answering(r), v.ptt);
  box($('rd-ptt'), t(pttWord), pttCls);
  $('rd-ptt-s').textContent = s.txSince[r && r.device] ? t('cat.radio.secs', { s: Math.round((Date.now() - s.txSince[r.device]) / 1000) }) : '';
  const f = hz(r);
  $('rd-dial').textContent = on && f ? `${M.mhz(f)} ${t('cat.radio.mhz_unit')} ${v.mode || ''}${v.data ? '-D' : ''}` : '—';
  $('rd-dial-band').textContent = on && f ? bandOf(f) : '';
  // REPEATER: the duplex and the tone, read or as last sent.
  const rep = $('rd-bar-rep');
  if (on && M.knows(r, 'duplex')) {
    const sh = M.shown(r, 'duplex', v.shift, (s.sent[r.device] || {}).shift);
    const off = M.shown(r, 'offset', v.offset_hz, (s.sent[r.device] || {}).offset);
    const tm = M.shown(r, 'tone', M.toneMode(v), (s.sent[r.device] || {}).tone_mode);
    const words = M.repWord(sh.v, off.v) || t('cat.radio.simplex');
    const dhz = tm.v === 'TSQL' ? v.tsql_dhz : v.tone_dhz;
    const tone = tm.v && tm.v !== 'OFF' && Number.isFinite(dhz) ? `${t(tm.v === 'TSQL' ? 'cat.radio.tsql' : 'cat.radio.t')} ${(dhz / 10).toFixed(1)}` : '';
    rep.replaceChildren(document.createTextNode(words), Object.assign(document.createElement('small'), { textContent: tone }));
  } else rep.innerHTML = '<span class="rd-dash">&mdash;</span>';
  // SUPPLY: what powers the radio as the label, the voltage as the value.
  const power = on && M.reads(r, 'supply') ? M.supply(v.vd_v) : null;
  $('rd-bar-vd-l').textContent = t(power === 'battery' ? 'cat.radio.battery' : power ? 'cat.radio.external' : 'cat.radio.supply');
  if (power) $('rd-bar-vd').textContent = `${v.vd_v.toFixed(1)} ${t('cat.radio.volt')}`;
  else $('rd-bar-vd').innerHTML = '<span class="rd-dash">&mdash;</span>';
  const gps = $('rd-bar-gps');
  if (r && M.reads(r, 'gps')) {
    const [gcls, key] = GPS_BOX[M.gpsState(s.gps)];
    gps.replaceChildren(Object.assign(document.createElement('span'), { className: `con-badge con-box rd-gps ${gcls}`.trim(), textContent: t(key) }));
  } else gps.innerHTML = '<span class="rd-dash">&mdash;</span>';
  const p = $('rd-power'), svc = svcOf(r);
  p.disabled = !r || !M.hasCat(r) || !svc;
  if (p.dataset.armed) return;
  const stopped = svc && (svc.running === false);
  p.className = `sbtn ${stopped ? 'ok' : 'cancel'}`;
  p.textContent = t(stopped ? 'cat.radio.start' : 'cat.radio.stop');
}

function bandOf(f) {
  const e = s.plan && s.plan.entries ? s.plan.entries.find((x) => x.layer === 'band' && f >= x.lo && f <= x.hi) : null;
  return e ? e.label : '';
}

function off(el, yes) { el.classList.toggle('rd-off', !!yes); }
function enable(el, on) { el.querySelectorAll('button').forEach((b) => { b.disabled = !on; }); }
function press(el, v) { el.querySelectorAll('[data-v]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === String(v)))); }
const why = (r, what) => (!M.hasCat(r) ? 'cat.radio.no_cat' : !answering(r) ? 'cat.radio.no_answer' : !M.sets(r, what) ? 'cat.radio.not_by_cat' : '');

function paintTune(r = radio()) {
  const card = $('rd-tune'), v = R(r), f = hz(r);
  const can = !!r && answering(r) && M.sets(r, 'freq');
  off(card, !can);
  card.classList.toggle('rd-locked', can && M.holder(v).tune);
  const hint = $('rd-tune-hint');
  if (!hint.classList.contains('rd-lock-word') || !can) {
    hint.classList.toggle('rd-lock-word', can && M.holder(v).tune);
    hint.textContent = !can ? t(why(r, 'freq') || 'cat.radio.no_answer') : M.holder(v).tune
      ? t('cat.radio.holds', { who: t(HOLDER[M.holder(v).who]) }) : t('cat.radio.tune_hint');
  }
  const el = $('rd-freq');
  if (el.children.length !== 12) {
    el.replaceChildren();
    M.digits(0).forEach((d, i) => {
      if (i === 3 || i === 6) el.append(Object.assign(document.createElement('span'), { className: 'pt', textContent: '.' }));
      el.append(Object.assign(document.createElement('span'), { className: 'd', textContent: '0' }));
    });
    el.append(Object.assign(document.createElement('span'), { className: 'u', textContent: t('cat.radio.mhz') }));
  }
  const ds = el.querySelectorAll('.d');
  M.digits(f).forEach((d, i) => {
    // Off: 000.000.000, dimmed alike; never dashes, which read as CW (the maintainer, 2026-10-21).
    ds[i].textContent = can ? d.d : '0';
    ds[i].dataset.place = String(d.place);
    ds[i].className = `d${can && d.lead ? ' lead' : ''}${can && d.place === s.place ? ' last' : ''}`;
  });
  dial.tape($('rd-tape-cv'), f, s.plan, s.mems.map((m) => m.f), !can);
}

function paintMeters(r) {
  const v = R(r), on = !!r && answering(r);
  const sig = on && M.reads(r, 's');
  off($('rd-signal'), !sig);
  const sqlOn = on && M.sets(r, 'sql');
  dial.lamps($('rd-sig-lamps'), M.SIG_LAMPS, sig && !v.ptt ? M.sLamps(v.strength_db) : 0, M.sZone, -1,
    sqlOn && Number.isFinite(v.squelch) ? Math.round(v.squelch * 18) - 1 : -1);
  $('rd-sig').textContent = sig ? (v.ptt ? t('cat.radio.tx') : M.sWord(v.strength_db)) : '';
  $('rd-open').textContent = sig && v.open != null ? t(v.open ? 'cat.radio.open' : 'cat.radio.closed') : sig ? '' : t(why(r, 's') || 'cat.radio.not_by_cat');
  off($('rd-squelch'), !sqlOn);
  enable($('rd-squelch'), sqlOn);
  dial.lamps($('rd-sql-lamps'), M.KNOB_LAMPS, sqlOn ? Math.round((v.squelch || 0) * M.KNOB_LAMPS) : 0);   // a lamp a press
  $('rd-sql').textContent = sqlOn && Number.isFinite(v.squelch) ? t('cat.radio.pct', { pct: Math.round(v.squelch * 100) }) : '—';
  $('rd-sql-hint').textContent = sqlOn ? t('cat.radio.knob') : t(why(r, 'sql'));
}

function paintMode(r) {
  const v = R(r), on = !!r && answering(r), can = on && M.sets(r, 'mode');
  const locked = can && M.holder(v).mode;
  const modes = $('rd-modes');
  if (modes.children.length !== M.MODES.length) {
    modes.replaceChildren(...M.MODES.map((m) => Object.assign(document.createElement('button'), { type: 'button', textContent: m })));
    [...modes.children].forEach((b) => { b.dataset.v = b.textContent; });
  }
  off($('rd-mode'), !can);
  $('rd-mode').classList.toggle('rd-locked', locked);
  [...modes.children].forEach((b) => { b.disabled = !can || !(r.modes || []).includes(b.dataset.v); });
  press(modes, can ? v.mode : '');
  const dataOn = can && M.sets(r, 'data') && M.DATA_MODES.includes(v.mode);
  enable($('rd-data'), dataOn);
  press($('rd-data'), M.knows(r, 'data') && on ? (v.data ? 'data' : 'voice') : '');
  $('rd-mode-lock').textContent = locked ? t('cat.radio.holder.winlink') : '';
  // FILTERS: the mode over its three, the chosen one lit.
  const fcan = on && M.sets(r, 'filter');
  const widths = fcan ? M.filters(v.mode, v.filter, v.width_hz) : null;
  off($('rd-filters'), !fcan);
  $('rd-filters').classList.toggle('rd-locked', fcan && locked);
  $('rd-fil-lock').textContent = fcan && locked ? t('cat.radio.holder.winlink') : '';
  $('rd-fil-mode').textContent = fcan ? (v.mode || '') : ' ';
  const fils = $('rd-fils');
  if (fils.children.length !== 3) {
    fils.replaceChildren(...[1, 2, 3].map(() => Object.assign(document.createElement('button'), { type: 'button' })));
    [...fils.children].forEach((b, i) => { b.dataset.v = String(i + 1); });
  }
  [...fils.children].forEach((b, i) => { b.textContent = widths ? M.widthLabel(widths[i]) : '—'; b.disabled = !widths; });
  press(fils, widths ? v.filter : '');
}

function paintRepeater(r) {
  const v = R(r), on = !!r && answering(r), can = on && M.sets(r, 'duplex');
  const card = $('rd-repeater'), sent = (r && s.sent[r.device]) || {};
  off(card, !can);
  card.classList.toggle('rd-mute', can && v.mode !== 'FM');
  card.classList.toggle('rd-locked', can && M.holder(v).tune);
  enable(card, can);
  const sh = M.shown(r, 'duplex', v.shift, sent.shift);
  const of = M.shown(r, 'offset', v.offset_hz, sent.offset);
  const tm = M.shown(r, 'tone', M.toneMode(v), sent.tone_mode);
  press($('rd-shift'), can ? sh.v : '');
  press($('rd-tones'), can ? tm.v : '');
  $('rd-offset').textContent = can && Number.isFinite(of.v) ? `${M.mhz(of.v)} ${t('cat.radio.mhz_unit')}` : '—';
  const dhz = M.shown(r, 'tone', tm.v === 'TSQL' ? v.tsql_dhz : v.tone_dhz, sent.tone).v;
  $('rd-tone').textContent = can && Number.isFinite(dhz) ? `${(dhz / 10).toFixed(1)} ${t('cat.radio.hz')}` : '—';
  // A value set and never read back is OASIS's own: said so, in blue.
  $('rd-rep-hint').textContent = !can ? t(why(r, 'duplex')) : (sh.set || of.set || tm.set) ? t('cat.radio.as_set') : '';
  $('rd-rep-hint').classList.toggle('rd-set', can && (sh.set || of.set || tm.set));
}

function paintLevels(r) {
  const v = R(r), on = !!r && answering(r);
  [['rd-af-row', 'af', 'rd-af-lamps', 'rd-af', v.af, (x) => t('cat.radio.pct', { pct: Math.round(x * 100) })],
    ['rd-rf-row', 'rf', 'rd-rf-lamps', 'rd-rf', v.rf_gain, (x) => t('cat.radio.pct', { pct: Math.round(x * 100) })],
    ['rd-pwr-row', 'rfpower', 'rd-pwr-lamps', 'rd-pwr', v.rf_power, (x) => { const w = M.watts(x, v.vd_v, r && r.watts, hz(r)); return w == null ? t('cat.radio.pct', { pct: Math.round(x * 100) }) : `${w} ${t('cat.radio.watt')}`; }]].forEach(([row, what, lamps, word, value, fmt]) => {
    const can = on && M.sets(r, what);
    off($(row), !can);
    enable($(row), can);
    dial.lamps($(lamps), M.KNOB_LAMPS, can ? Math.round((value || 0) * M.KNOB_LAMPS) : 0);     // as every knob's, MONITOR's too
    $(word).textContent = can && Number.isFinite(value) ? fmt(value) : '—';
  });
  // RX GAIN: the DigiRig's sound card, not the radio's CAT: set whether or not CAT answers.
  const gain = !!r && Number.isInteger(r.rx_gain);
  off($('rd-rxg-row'), !gain);
  enable($('rd-rxg-row'), gain);
  dial.lamps($('rd-rxg-lamps'), M.KNOB_LAMPS, gain ? Math.round((r.rx_gain / r.rx_gain_max) * M.KNOB_LAMPS) : 0);
  $('rd-rxg').textContent = gain ? `${M.gainDb(r.rx_gain, r.rx_gain_db)} ${t('cat.radio.db_unit')}` : '—';
  // A card each: one the radio does not take by CAT says why in its corner.
  const cantSay = t(r && M.hasCat(r) && on ? 'cat.radio.not_by_cat' : why(r, 'af'));
  [['rd-af-row', 'af'], ['rd-rf-row', 'rf'], ['rd-pwr-row', 'rfpower']].forEach(([row, what]) => {
    $(`${row}-hint`).textContent = on && M.sets(r, what) ? '' : cantSay;
  });
  $('rd-rxg-row-hint').textContent = gain ? '' : t('cat.radio.no_rx_gain');
}

function paintTransmit(r) {
  const v = R(r), tx = !!v.ptt, secs = s.txSince[r && r.device] ? (Date.now() - s.txSince[r.device]) / 1000 : 0;
  $('rd-tx').classList.toggle('idle', !tx);
  dial.lamps($('rd-txs-lamps'), M.TX_LAMPS, tx ? M.txLamps(secs) : 0, M.txZone);
  $('rd-txs').textContent = tx ? t('cat.radio.of_180', { s: Math.round(secs) }) : '—';
  [['rd-po-row', 'po', 'rd-po-lamps', 'rd-po', 20, tx ? Math.round(((v.po_w || 0) / 10) * 20) : 0, (i) => (i < 16 ? 'g' : 'a'),
    tx && Number.isFinite(v.po_w) ? `${v.po_w.toFixed(1)} ${t('cat.radio.watt')}` : '—'],
  ['rd-swr-row', 'swr', 'rd-swr-lamps', 'rd-swr', 20, tx && Number.isFinite(v.swr) ? Math.round(((v.swr - 1) / 2) * 20) : 0,
    (i) => (i < 5 ? 'g' : i < 10 ? 'a' : 'r'), tx && Number.isFinite(v.swr) ? v.swr.toFixed(1) : '—'],
  ['rd-alc-row', 'alc', 'rd-alc-lamps', 'rd-alc', 20, tx ? Math.round((v.alc || 0) * 20) : 0, (i) => (i < 14 ? 'g' : 'r'),
    tx && Number.isFinite(v.alc) ? t('cat.radio.pct', { pct: Math.round(v.alc * 100) }) : '—']].forEach(([row, what, lamps, word, n, on, zone, text]) => {
    const has = !!r && M.reads(r, what);
    off($(row), !has);
    dial.lamps($(lamps), n, has ? on : 0, zone);
    $(word).textContent = has ? text : '—';
  });
  const keyed = $('rd-keyed');
  const who = M.holder(v).who;
  keyed.textContent = tx ? t('cat.radio.keyed_by', { who: t(HOLDER[who === 'free' ? 'winlink' : who]) }) : t('cat.radio.only_they_key');
  keyed.classList.toggle('rd-keyed', tx);
}

function paintAudio(r) {
  const can = !!r && answering(r) && !!A();
  const b = $('rd-listen');
  b.disabled = !can && !s.listening;
  b.setAttribute('aria-pressed', String(s.listening));
  $('rd-playing').textContent = t(s.listening ? 'cat.radio.this_screen' : 'cat.radio.not_playing');
  $('rd-listen-hint').textContent = t(M.hasCat(r) ? 'cat.radio.its_card' : 'cat.radio.digirig_card');
  dial.lamps($('rd-vol-lamps'), M.KNOB_LAMPS, Math.round((s.vol / 100) * M.KNOB_LAMPS), (i) => (i < 12 ? 'b' : i < 17 ? 'a' : 'r'));
  $('rd-vol').textContent = String(s.vol);
}

async function stepGain(r, by) {
  if (!r || !Number.isInteger(r.rx_gain)) return;
  const value = Math.max(0, Math.min(r.rx_gain_max, r.rx_gain + by));
  if (value === r.rx_gain) return;
  const reply = await link.gain(r.device, value);
  if (!reply.ok) { note(reply.error || t('cat.radio.refused')); return; }
  r.rx_gain = value;                         // kept as the device's RX gain; nothing restarts
  paintLevels(r);
}

let peak = 0;
function paintLevel() {
  const lv = s.listening && A() ? A().levels(1, 200, 3000) : null;
  const db = lv && Number.isFinite(lv[0]) ? lv[0] : null;
  const x = M.audioLevel(db);
  peak = Math.max(x, peak - 0.03);
  dial.lamps($('rd-level'), 30, Math.round(x * 30), (i) => (i < 20 ? 'g' : i < 26 ? 'a' : 'r'), peak > 0 ? Math.round(peak * 30) - 1 : -1);
  if (s.txSince[(radio() || {}).device]) { paintTransmit(radio()); paintBar(radio()); }
}

function paintServices(r) {
  const el = $('rd-ports');
  if (!r) { el.replaceChildren(); return; }
  const kind = s.kinds[r.kind] || {};
  const rows = (kind.ports || []).map((p) => {
    const mine = s.services.filter((x) => (x.feeder && x.feeder.device === r.device && x.feeder.port === p.id)
      || (x.automatic && (x.feeders || []).some((f) => f.device === r.device && f.port === p.id)));
    const line = document.createElement('div');
    line.className = 'rd-port';
    line.append(Object.assign(document.createElement('span'), { className: 'rd-lbl', textContent: p.id }));
    const svcs = document.createElement('span');
    svcs.className = 'rd-svcs';
    if (!mine.length) {
      const can = [...new Set((p.routes || []).flatMap((x) => [].concat(x.service)))].map(serviceName).join(' · ');
      svcs.append(svc(t('cat.radio.not_connected'), '', can ? t('cat.radio.can_feed', { services: can }) : ''));
    }
    mine.forEach((x) => {
      const st = x.flowing === false && x.state === 'active' ? 'silent' : x.state;
      svcs.append(svc(serviceName(x.id), SVC_CLASS[st] || '', t(SVC_TEXT[st] || 'station.view.state.unknown',
        { service: x.needs ? serviceName(x.needs.service) : '' })));
    });
    line.append(svcs);
    return line;
  });
  el.replaceChildren(...rows);
}
function svc(name, cls, word) {
  const out = document.createElement('span');
  out.className = 'rd-svc';
  out.append(Object.assign(document.createElement('span'), { className: `con-dot ${cls}`.trim(), textContent: name }),
    Object.assign(document.createElement('span'), { className: 'rd-hint', textContent: word }));
  return out;
}

function facts(el, rows) {
  el.replaceChildren(...rows.flatMap(([k, v, cls]) => [Object.assign(document.createElement('dt'), { textContent: k }),
    Object.assign(document.createElement('dd'), { className: cls || '', textContent: v })]));
}

function paintHold(r) {
  const v = R(r), h = M.holder(v);
  const locks = [h.tune && t('cat.radio.lock.tuning'), h.tune && t('cat.radio.lock.repeater'), h.mode && t('cat.radio.lock.mode')].filter(Boolean);
  const rest = v.gateway && v.gateway.rest_hz ? `${M.mhz(v.gateway.rest_hz)} ${t('cat.radio.mhz_unit')}` : '—';
  facts($('rd-hold'), [
    [t('cat.radio.now'), t(HOLDER[h.who]), h.who === 'free' ? '' : 'rd-lock-word'],
    [t('cat.radio.locks'), locks.length ? locks.join(', ') : t('cat.radio.lock.nothing')],
    [t('cat.radio.why'), t(h.who === 'winlink' && !(r && (r.extras || []).includes('winlink_hold')) ? 'cat.radio.why.winlink_mode' : WHY[h.who])],
    [t('cat.radio.rests_on'), rest],
  ]);
}

const PTT_WORD = { cat: 'cat.setup.ptt.cat', rts: 'cat.setup.ptt.rts', dtr: 'cat.setup.ptt.dtr', vox: 'cat.setup.ptt.vox' };
function paintFacts(r) {
  if (!$('rd-facts')) return;                    // the side column not drawn (yet)
  if (!r) { facts($('rd-facts'), []); return; }
  const l = linkOf(r);
  const word = !l || l.answering == null ? t('cat.radio.state.waiting') : t(l.answering ? 'cat.radio.answering' : 'cat.radio.state.noanswer');
  facts($('rd-facts'), [
    [t('cat.radio.fact.link'), word, l && l.answering ? '' : 'rd-lock-word'],
    [t('cat.radio.fact.port'), `${t('cat.radio.slot', { n: r.slot })} · ${r.baud || '—'}`],
    [t('cat.radio.fact.model'), M.hasCat(r) ? `${r.name} · ${t('cat.radio.hamlib', { n: r.hamlib })}` : r.name || '—'],
    [t('cat.radio.fact.ptt'), t(PTT_WORD[r.ptt] || PTT_WORD.cat)],
  ]);
}

// -- the memories (the side column) ----------------------------------------------------------
function paintMemories(r = radio()) {
  if (!side) return;
  const v = R(r), f = hz(r), can = !!r && answering(r) && M.sets(r, 'freq'), locked = M.holder(v).tune;
  const here = can ? M.at(s.mems, f) : null;
  const store = side.querySelector('#rd-store');
  store.disabled = !can;
  if (!(here && store.dataset.armed)) {                              // FORGET armed: its CONFIRM stays
    delete store.dataset.armed;
    store.className = `sbtn ${here ? 'cancel' : 'ok'} rd-store`;
    store.textContent = here ? t('cat.radio.forget', { f: M.mhz(here.f) }) : can ? t('cat.radio.store', { f: M.mhz(f), mode: v.mode || '' }) : t('cat.radio.store_none');
  }
  side.querySelector('#rd-mem-hint').textContent = !can ? t(why(r, 'freq') || 'cat.radio.no_answer')
    : locked ? t('cat.radio.holds', { who: t(HOLDER[M.holder(v).who]) }) : t('cat.radio.click_tunes');
  const list = side.querySelector('#rd-list'), shown = s.mems.filter((m) => M.matches(m, s.find));
  if (!shown.length) {
    list.replaceChildren(Object.assign(document.createElement('div'), { className: 'con-mem-empty', textContent: t(s.mems.length ? 'cat.radio.none_found' : 'cat.radio.no_memories') }));
    return;
  }
  list.replaceChildren(...shown.map((m) => {
    const it = document.createElement('div');
    it.className = `con-mem-it${here && here.f === m.f ? ' on' : ''}${!can || locked ? ' off' : ''}`;
    it.dataset.f = String(m.f);
    const rep = M.repWord(m.shift, m.offset) || t('cat.radio.simplex');
    const tone = m.tone_mode !== 'OFF' ? ` · ${t(m.tone_mode === 'TSQL' ? 'cat.radio.tsql' : 'cat.radio.t')} ${(m.tone / 10).toFixed(1)}` : '';
    const fq = Object.assign(document.createElement('span'), { className: 'f', textContent: `${M.mhz(m.f)} ` });
    fq.append(Object.assign(document.createElement('span'), { className: 'm', textContent: `${m.mode} · ${bandOf(m.f)}` }));
    // At its end, as MONITOR's: the repeater it needs, over CHIRP's Location.
    const end = Object.assign(document.createElement('span'), { className: 'con-mem-end' });
    end.append(Object.assign(document.createElement('span'), { className: 'm', textContent: `${rep}${tone}` }));
    if (Number.isInteger(m.ch)) end.append(Object.assign(document.createElement('span'), { className: 'con-mem-ch', textContent: String(m.ch) }));
    it.append(fq, end, Object.assign(document.createElement('span'), { className: 'nm', textContent: m.name || t('cat.radio.unnamed') }));
    return it;
  }));
}

export function overlay(column) {
  side = column;
  // MONITOR's side column, one look (css/common.css con-side): the memories, the column's whole height.
  column.innerHTML = `<div class="con-side"><section class="con-card con-mem"><div class="con-card-h"><b data-text="cat.radio.memories"></b><span class="rd-sp"></span><span class="rd-hint" id="rd-mem-hint"></span></div>
    <div class="con-mem-body"><input class="con-mem-find" id="rd-find" type="search" autocomplete="off" spellcheck="false" data-placeholder="cat.radio.find"></div>
    <div class="con-mem-list" id="rd-list"></div>
    <div class="con-mem-body con-mem-keep"><button type="button" class="sbtn ok rd-store" id="rd-store"></button></div>
    <div class="con-mem-body con-mem-foot"><button type="button" class="ctl-btn nav" id="rd-load" data-text="cat.radio.load"></button>
      <button type="button" class="ctl-btn nav" id="rd-save" data-text="cat.radio.save"></button></div></section></div>`;
  apply(column);
  column.querySelector('#rd-find').addEventListener('input', (e) => { s.find = e.target.value; paintMemories(); });
  column.querySelector('#rd-store').addEventListener('click', storeHere);
  column.querySelector('#rd-load').addEventListener('click', () => loadChirp('chirp'));
  column.querySelector('#rd-save').addEventListener('click', saveChirp);
  column.querySelector('#rd-list').addEventListener('click', (e) => {
    const it = e.target.closest('.con-mem-it[data-f]');
    if (it && !it.classList.contains('off')) recall(s.mems.find((m) => m.f === Number(it.dataset.f)));
  });
  paintMemories();
}

// LOAD: a CHIRP plan becomes RADIO's memories (the list replaced): the shared plans (chirp/,
// which SIGINT loads too) or RADIO's own saves (radios/), a button in the picker between them.
let planFile = '';
const FOLDERS = { chirp: ['cat.radio.shared_plans', 'radios', 'cat.radio.my_saves'], radios: ['cat.radio.my_saves', 'chirp', 'cat.radio.shared_plans'] };
function loadChirp(root = 'chirp') {
  const [title, other, otherLabel] = FOLDERS[root];
  formBackup.openBrowser((path) => {
    formBackup.readTree(root, path).then(async (text) => {
      const r = chirp.parse(text, t);
      if (r.error) { formBackup.toast(r.error, true); return; }
      const mems = chirp.toMemories(r.channels);
      const saved = await link.saveMemories(mems);
      if (!saved) { formBackup.toast(t('cat.radio.refused'), true); return; }
      s.mems = saved;
      planFile = String(path).split('/').pop();
      const skipped = r.channels.length - saved.length;
      formBackup.toast(skipped ? t('cat.radio.loaded_skipped', { n: saved.length, skipped, file: planFile })
        : t('cat.radio.loaded', { n: saved.length, file: planFile }), !!skipped);
      paintMemories(); paintTune();
    }).catch((err) => formBackup.toast(t('cat.radio.read_failed', { error: (err && err.message) || '' }), true));
  }, { title: t(title), root, accept: '.csv',
    actions: [{ label: t(otherLabel), onClick: (close) => { close(); loadChirp(other); } }] });
}

// SAVE: RADIO's memories as a CHIRP plan in RADIO's own folder (radios), a new file each time,
// its name stamped: the plan it loaded (shared or its own) stays as it was.
async function saveChirp() {
  const j = await link.saveChirp(stampedName(planFile, 'radio-memories'), chirp.exportCsv(s.mems));
  formBackup.toast(j.ok ? t('cat.radio.saved', { n: s.mems.length, file: j.saved }) : (j.error || t('cat.radio.refused')), !j.ok);
}

async function storeHere(e) {
  const r = radio(), v = R(r), f = hz(r);
  if (!r || !f) return;
  const here = M.at(s.mems, f), sent = s.sent[r.device] || {};
  // FORGET is pressed twice (a memory lost in a drill is lost when it is needed): CONFIRM, then it goes.
  if (here && !confirmPress(e.currentTarget, t('cat.radio.confirm'), () => paintMemories())) return;
  const next = here ? M.remove(s.mems, here.f) : M.store(s.mems, {
    f, mode: v.mode || 'FM', name: '', shift: M.shown(r, 'duplex', v.shift, sent.shift).v || 'S',
    offset: M.shown(r, 'offset', v.offset_hz, sent.offset).v || 0, tone_mode: M.shown(r, 'tone', M.toneMode(v), sent.tone_mode).v || 'OFF',
    tone: (M.toneMode(v) === 'TSQL' ? v.tsql_dhz : v.tone_dhz) || sent.tone || 1000 });
  const saved = await link.saveMemories(next);
  if (saved) s.mems = saved;
  paintMemories(); paintTune();
}

function recall(m) {
  const r = radio(), v = R(r);
  if (!m || !r) return;
  tuneTo(m.f, true);
  if (m.mode !== v.mode && M.sets(r, 'mode') && (r.modes || []).includes(m.mode) && !M.holder(v).mode) send('mode', { mode: m.mode });
  if (M.sets(r, 'duplex')) {
    sendSet('shift', { shift: m.shift }, { shift: m.shift });
    if (m.shift !== 'S') sendSet('offset', { hz: m.offset }, { offset: m.offset });
    sendSet('tone_mode', { mode: m.tone_mode }, { tone_mode: m.tone_mode });
    if (m.tone_mode !== 'OFF') sendSet('tone', { dhz: m.tone, which: m.tone_mode }, { tone: m.tone });
  }
}

// -- tuning ----------------------------------------------------------------------------------
function tuneTo(f, now = false) {
  const r = radio();
  if (!r || !answering(r) || !M.sets(r, 'freq')) return;
  if (M.holder(R(r)).tune) { note(t('cat.radio.holds', { who: t(HOLDER[M.holder(R(r)).who]) })); return; }
  const want = M.clampHz(f);
  s.want[r.device] = want; s.wantTo[r.device] = Date.now() + PENDING_MS;
  paintTune(r); paintBar(r);
  clearTimeout(tuneTimer);
  tuneTimer = setTimeout(() => sendTune(r.device), now ? 0 : M.DIAL_MS);
}

// One tune in flight per radio; clicks meanwhile leave only the latest to send
// (a one-wire CI-V, the IC-7000 on a DigiRig, lost tunes sent on top of each other).
const inFlight = {};
function sendTune(device) {
  if (inFlight[device]) { inFlight[device].again = true; return; }
  const hz = s.want[device];
  if (hz == null) return;
  inFlight[device] = { again: false };
  link.control(device, 'tune', { hz }).then((x) => {
    const again = inFlight[device].again && s.want[device] !== hz;
    delete inFlight[device];
    adopt(device, x);
    if (again) sendTune(device);
  });
}

function wire() {
  // HELD BY WINLINK: a press lists the stations Winlink called before; a press on one calls
  // it in the background, so the operator stays here and watches the radio (the maintainer's).
  const holder = $('rd-holder'), calls = $('rd-calls');
  const closeCalls = () => { calls.hidden = true; };
  const openCalls = async () => {
    if (!holder.classList.contains('rd-opens')) return;
    if (!calls.hidden) { closeCalls(); return; }
    const list = $('rd-calls-list');
    list.replaceChildren();
    calls.hidden = false;
    const stations = await link.recentStations();
    if (calls.hidden) return;
    list.replaceChildren(...stations.map((st) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'sbtn ok';
      b.textContent = st.hz ? `${st.call} · ${M.mhz(st.hz, 3)}` : st.call;
      b.addEventListener('click', async () => {
        closeCalls();
        const out = await link.callStation(st);
        note(out.ok ? t('cat.radio.calls.calling', { call: st.call }) : out.error || t('cat.radio.refused'));
      });
      return b;
    }));
    $('rd-calls-hint').textContent = t(stations.length ? 'cat.radio.calls.hint' : 'cat.radio.calls.none');
  };
  holder.addEventListener('click', openCalls);
  holder.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openCalls(); } });
  $('rd-calls-open').addEventListener('click', () => { closeCalls(); ask('winlink'); });
  // Quick release (the maintainer): Winlink's connection on this radio dropped, as STATION's DROP;
  // it holds the radio again only when connected again in STATION. Pressed twice, as every stop.
  const release = $('rd-calls-release');
  release.addEventListener('click', async () => {
    if (!confirmPress(release, t('cat.radio.calls.release_confirm'), () => { release.textContent = t('cat.radio.calls.release'); })) return;
    release.textContent = t('cat.radio.calls.release');
    const r = radio(), fed = r ? M.winlinkFeed(s.services, r.device) : null;
    closeCalls();
    if (!fed) return;
    const out = await link.drop(fed);
    note(out.ok ? t('cat.radio.calls.released') : out.error || t('cat.radio.refused'));
  });
  document.addEventListener('click', (e) => { if (!calls.hidden && !calls.contains(e.target) && e.target !== holder) closeCalls(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeCalls(); });
  root.addEventListener('click', (e) => {
    const strip = e.target.closest('[data-radio]');
    if (strip) {
      const d = strip.dataset.radio, it = s.radios.find((x) => x.device === d);
      // The radio shown, or one not there: offer to disconnect it. Another: show it.
      if (d === (radio() || {}).device || (it && absent(it))) s.offer = s.offer === d ? null : d;
      else { s.sel = d; s.offer = null; write('oasis_radio_sel', s.sel); stopListening(); }
      paint();
      return;
    }
    const b = e.target.closest('button');
    if (!b || b.disabled) return;
    const r = radio(), v = R(r);
    if (b.parentElement && b.parentElement.id === 'rd-modes') send('mode', { mode: b.dataset.v });
    else if (b.parentElement && b.parentElement.id === 'rd-data') send('data', { on: b.dataset.v === 'data' });
    else if (b.parentElement && b.parentElement.id === 'rd-fils') send('filter', { n: Number(b.dataset.v) });
    else if (b.parentElement && b.parentElement.id === 'rd-shift') sendSet('shift', { shift: b.dataset.v }, { shift: b.dataset.v });
    else if (b.parentElement && b.parentElement.id === 'rd-tones') sendSet('tone_mode', { mode: b.dataset.v }, { tone_mode: b.dataset.v });
    else if (b.classList.contains('nudge')) {
      const by = Number(b.dataset.by), k = b.dataset.k, sent = (r && s.sent[r.device]) || {};
      if (k === 'rxgain') stepGain(r, by);
      if (k === 'vol') { s.vol = Math.max(0, Math.min(100, s.vol + by * 5)); write('oasis_radio_volume', s.vol); if (A()) A().setVolume(s.vol); paintAudio(r); }
      if (k === 'sql') send('level', { name: 'SQL', value: M.stepSql(v.squelch, by) });
      if (k === 'AF') send('level', { name: 'AF', value: M.stepLevel(v.af, by) });
      if (k === 'RF') send('level', { name: 'RF', value: M.stepLevel(v.rf_gain, by) });
      if (k === 'RFPOWER') send('level', { name: 'RFPOWER', value: M.stepLevel(v.rf_power, by) });
      if (k === 'offset') {
        const was = M.shown(r, 'offset', v.offset_hz, sent.offset).v || 0, hzv = Math.max(0, was + by * M.OFFSET_STEP);
        sendSet('offset', { hz: hzv }, { offset: hzv });
      }
      if (k === 'tone') {
        const tm = M.shown(r, 'tone', M.toneMode(v), sent.tone_mode).v || 'TONE';
        const dhz = M.stepTone(M.shown(r, 'tone', tm === 'TSQL' ? v.tsql_dhz : v.tone_dhz, sent.tone).v, by);
        sendSet('tone', { dhz, which: tm === 'TSQL' ? 'TSQL' : 'TONE' }, { tone: dhz });
      }
    } else if (b.id === 'rd-power') power(b);
    else if (b.id === 'rd-disconnect') disconnect(b);
    else if (b.id === 'rd-offer-keep') { s.offer = null; paint(); }
    else if (b.id === 'rd-listen') { if (s.listening) stopListening(); else startListening(); }
    else if (b.id === 'rd-station') import('/layout/panels.js').then((m) => m.show('station')).catch(() => {});
    else if (b.classList.contains('rd-setup-open')) setup.toggle(radio() && radio().device);
  });
  const freq = $('rd-freq');
  freq.addEventListener('mousedown', (e) => {
    const d = e.target.closest('.d');
    if (!d) return;
    const rc = d.getBoundingClientRect(), up = e.clientY < rc.top + rc.height / 2;
    s.place = Number(d.dataset.place); write('oasis_radio_place', s.place);
    tuneTo(hz(radio()) + (up ? 1 : -1) * 10 ** s.place, true);
  });
  freq.addEventListener('wheel', (e) => {
    const d = e.target.closest('.d');
    if (!d) return;
    e.preventDefault();
    s.place = Number(d.dataset.place);
    tuneTo(hz(radio()) + (e.deltaY < 0 ? 1 : -1) * 10 ** s.place);
  }, { passive: false });
  const tapeEl = $('rd-tape');
  tapeEl.addEventListener('pointerdown', (e) => {
    const r = radio();
    if (!r || !answering(r)) return;
    const x0 = e.clientX, hz0 = hz(r), w = tapeEl.getBoundingClientRect().width;
    tapeEl.setPointerCapture(e.pointerId);
    const move = (m) => tuneTo(M.snap(hz0 - ((m.clientX - x0) / w) * M.TAPE_HZ));
    const up = () => { tapeEl.removeEventListener('pointermove', move); tapeEl.removeEventListener('pointerup', up); };
    tapeEl.addEventListener('pointermove', move);
    tapeEl.addEventListener('pointerup', up);
  });
  tapeEl.addEventListener('wheel', (e) => { e.preventDefault(); tuneTo(M.snap(hz(radio())) + (e.deltaY < 0 ? 1 : -1) * M.TAPE_STEP); }, { passive: false });
  tapeEl.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    tuneTo(M.snap(hz(radio())) + (e.key === 'ArrowRight' ? 1 : -1) * M.TAPE_STEP);
  });
}

async function power(b) {
  const r = radio(), svc = svcOf(r);
  if (!svc) return;
  if (svc.running === false) { await link.intent(svc.id, true); return; }
  if (!confirmPress(b, t('cat.radio.confirm'), () => paintBar(radio()))) return;
  stopListening();
  await link.intent(svc.id, false);
}

// -- listening -------------------------------------------------------------------------------
function startListening() {
  const r = radio();
  if (!r || !A()) return;
  s.listening = true;
  A().setVolume(s.vol);
  A().play(`${link.base(r.slot)}/audio`, OWNER, { gainDb: M.GAIN_DB, onEnd: () => { if (s.listening) { s.listening = false; paintAudio(radio()); } } });
  paintAudio(r);
}
function stopListening() {
  if (s.listening && A() && A().owner() === OWNER) A().stop();
  s.listening = false;
  if (root) paintAudio(radio());
}

// -- the panel ---------------------------------------------------------------------------------
export async function mount(container) {
  root = container;
  if (!window.OasisBandPlan) await script('/js/band-plan.js');
  if (window.OasisBandPlan) window.OasisBandPlan.text = t;
  if (!window.OasisStationAudio) await script('/plugins/radio/station-audio.js');      // the radio plugin's player, if installed
  wire();
  setup.mount(container, (device) => {             // saved: the radio just set up is the one shown
    if (device) { s.sel = device; write('oasis_radio_sel', device); }
    loadRadios();
  });
  s.access = accessCell.mount(container.querySelector('.con-bar'), ['approved', 'master']);   // START/STOP, a call; DROP
  keepWidest($('rd-power'), ['cat.radio.start', 'cat.radio.stop', 'cat.radio.confirm']);
  keepWidest($('rd-disconnect'), ['cat.radio.disconnect', 'cat.radio.confirm']);
  keepWidest($('rd-calls-release'), ['cat.radio.calls.release', 'cat.radio.calls.release_confirm']);
  subscribe('hardware.services', (env) => {
    s.services = env.data || [];
    const ids = s.services.filter((x) => (x.of || x.id) === 'cat' && !x.placeholder).map((x) => `${x.id}:${x.slot}`).join(',');
    if (ids !== s.ids) { s.ids = ids; loadRadios(); } else paint();
  });
  subscribe('gps.fix', (env) => { s.gps = env.data || null; paintBar(radio()); });
  fetch('/api/hardware', { cache: 'no-store' }).then((x) => x.json()).then((j) => { s.kinds = j.kinds || {}; paint(); }).catch(() => {});
  link.bandPlan().then((plan) => { s.plan = plan; paint(); });
  link.memories().then((list) => { s.mems = list; paintMemories(); paintTune(); });
  paint();
}

export function show() {
  s.shown = true;
  tick = setInterval(paintLevel, 200);
  paint();
  s.access?.();
}

export function hide() {
  s.shown = false;
  clearInterval(tick);                          // the audio plays on, as SIGINT's
}
