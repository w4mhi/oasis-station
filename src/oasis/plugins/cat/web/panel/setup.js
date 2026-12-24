// RADIO SETUP: any radio Hamlib knows on any CAT port, as WSJT-X's settings do. One job per
// button (setup-model.js buttons): CONNECT puts the form on the port and connects it (APPLY
// restarts a connected one), TEST asks the radio (never keys), SAVE keeps it in MY RADIOS
// after a TEST that answered; a MY RADIOS row's LOAD fills the form. STATION has nothing left to do.
import { t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import { keepWidest } from '/js/widest.js';
import * as S from './setup-model.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const HANDSHAKE = { none: 'cat.setup.handshake.none', hardware: 'cat.setup.handshake.hardware' };
const WORD = { freq: 'cat.setup.word.freq', mode: 'cat.setup.word.mode', s: 'cat.setup.word.s', rfpower: 'cat.setup.word.rfpower',
  po: 'cat.setup.word.po', swr: 'cat.setup.word.swr', sql: 'cat.setup.word.sql', tone: 'cat.setup.word.tone' };
const READS = ['freq', 'mode', 's', 'rfpower', 'po', 'swr'];
const SETS = ['freq', 'mode', 'sql', 'rfpower', 'tone'];
// mine: MY RADIOS (data/cat/radios.json); passed: the settings the last TEST that answered was made with.
const st = { root: null, ports: [], rigs: null, device: null, form: null, saved: null, caps: null, onSaved: null,
  mine: [], passed: null };
const PTT = { cat: 'cat.setup.ptt.cat', rts: 'cat.setup.ptt.rts', dtr: 'cat.setup.ptt.dtr', vox: 'cat.setup.ptt.vox' };
const $ = (id) => st.root.querySelector(`#${id}`);

async function getJson(url) {
  try {
    const r = await fetch(url, { cache: 'no-store' });
    return await r.json();
  } catch {
    return {};
  }
}

async function postJson(url, body) {
  try {
    const r = await fetch(url, { method: 'POST', cache: 'no-store', headers: HEADERS, body: JSON.stringify(body) });
    return { status: r.status, ...(await r.json().catch(() => ({}))) };
  } catch {
    return { ok: false, error: t('cat.setup.no_answer') };
  }
}

function option(value, text) {
  return Object.assign(document.createElement('option'), { value: String(value), textContent: text });
}

function facts(el, rows) {
  el.replaceChildren(...rows.flatMap(([k, v, cls]) => [Object.assign(document.createElement('dt'), { textContent: k }),
    Object.assign(document.createElement('dd'), { className: cls || '', textContent: v })]));
}

function say(key, vars, cls) {
  const el = $('rd-setup-note');
  el.textContent = key ? t(key, vars) : '';
  el.className = `rd-hint ${cls || ''}`.trim();
}

const port = () => st.ports.find((p) => p.device === st.device) || null;
const connected = () => !!(port() && port().connected);
const CONNECT = { connect: 'cat.setup.connect', apply: 'cat.setup.apply' };

// -- painting ---------------------------------------------------------------------------------
function paintPorts() {
  const sel = $('rd-setup-port');
  sel.replaceChildren(...st.ports.map((p) => option(p.device,
    `${p.label || t(`hardware.${p.kind}`)} · ${p.identity || ''}${p.present ? '' : ` · ${t('cat.setup.absent')}`}`)));
  sel.value = st.device || '';
  $('rd-setup-empty').hidden = st.ports.length > 0;
  $('rd-setup-form').hidden = !st.ports.length;
}

function paintRigs() {
  const sel = $('rd-setup-rig'), found = S.findRigs(st.rigs, $('rd-setup-find').value);
  const chosen = (st.rigs || []).find((r) => r.rig === st.form.rig);
  const rows = [option(0, t('cat.setup.no_cat'))];
  if (chosen && !found.includes(chosen)) rows.push(option(chosen.rig, `${S.rigName(chosen)} · ${chosen.rig}`));
  rows.push(...found.map((r) => option(r.rig, `${S.rigName(r)} · ${r.rig}${r.status === 'Stable' ? '' : ` · ${r.status}`}`)));
  sel.replaceChildren(...rows);
  sel.value = String(st.form.rig || 0);
}

function paintForm() {
  const f = st.form;
  $('rd-setup-baud').value = String(f.baud);
  $('rd-setup-serial').value = f.serial;
  $('rd-setup-handshake').value = f.handshake;
  $('rd-setup-civ').value = f.civ || '';
  $('rd-setup-civ').placeholder = st.caps && st.caps.civ ? st.caps.civ : '';
  const choices = S.pttChoices(f.rig);
  $('rd-setup-ptt').querySelectorAll('[data-v]').forEach((b) => {
    b.hidden = !choices.includes(b.dataset.v);
    b.setAttribute('aria-pressed', String(b.dataset.v === f.ptt));
  });
  const c = st.caps;
  facts($('rd-setup-caps'), !f.rig ? [] : !c ? [[t('cat.setup.hamlib'), t('cat.setup.hamlib_unknown')]] : [
    [t('cat.setup.hamlib'), `${c.name} · ${c.status}`],
    [t('cat.setup.reads'), READS.filter((w) => c.reads.includes(w)).map((w) => t(WORD[w])).join(', ') || '—'],
    [t('cat.setup.sets'), SETS.filter((w) => c.sets.includes(w)).map((w) => t(WORD[w])).join(', ') || '—'],
  ]);
  paintMine();
  const kiss = !!(port() && port().kiss);
  const bad = kiss ? 'cat.setup.kiss' : S.problem(f);
  const b = S.buttons({ form: f, saved: st.saved, connected: connected(), passed: st.passed, kiss });
  $('rd-setup-connect').textContent = t(CONNECT[b.connect.label]);
  $('rd-setup-connect').disabled = !st.device || !b.connect.enabled;
  $('rd-setup-test').disabled = !b.test;
  $('rd-setup-save').disabled = !b.save;
  if (bad) say(bad, {}, 'rd-lock-word');
}

// -- MY RADIOS ----------------------------------------------------------------------------------
function paintMine() {
  $('rd-mine-none').hidden = st.mine.length > 0;
  $('rd-mine').replaceChildren(...st.mine.map((r) => {
    const row = Object.assign(document.createElement('div'), { className: 'rd-line rd-mine-row' });
    const what = [r.baud, r.serial, `${t('cat.setup.ptt')} ${t(PTT[r.ptt])}`, r.civ].filter(Boolean).join(' · ');
    const load = Object.assign(document.createElement('button'), { type: 'button', className: 'sbtn ok', textContent: t('cat.setup.load') });
    const forget = Object.assign(document.createElement('button'), { type: 'button', className: 'sbtn cancel', textContent: t('cat.setup.forget') });
    load.dataset.load = String(r.rig);
    forget.dataset.forget = String(r.rig);
    if (st.form && S.same(r, st.form)) {             // what the form holds already: shown as loaded
      row.classList.add('on');
      Object.assign(load, { disabled: true, textContent: t('cat.setup.loaded') });
    }
    load.disabled = load.disabled || !st.device;
    keepWidest(load, ['cat.setup.load', 'cat.setup.loaded']);
    row.append(Object.assign(document.createElement('b'), { textContent: r.name }),
      Object.assign(document.createElement('span'), { className: 'rd-hint', textContent: what }),
      Object.assign(document.createElement('span'), { className: 'rd-sp' }), load, forget);
    return row;
  }));
}

async function loadMine() {
  st.mine = (await getJson('/api/cat/myradios')).radios || [];
  paintMine();
}

/** A MY RADIOS row's LOAD: its settings in the form; CONNECT puts them on the port. */
async function loadRadio(rig) {
  const r = st.mine.find((x) => x.rig === rig);
  if (!r || !st.form) return;
  st.form = { ...st.form, rig: r.rig, baud: r.baud, serial: r.serial, handshake: r.handshake, civ: r.civ, ptt: r.ptt };
  await loadCaps();
  facts($('rd-setup-result'), []);
  paintRigs();
  paintForm();
  say('cat.setup.loaded_note', { name: r.name });
}

async function forgetRadio(b, rig) {
  if (!confirmPress(b, t('cat.radio.confirm'), () => { b.textContent = t('cat.setup.forget'); })) return;
  const r = await fetch(`/api/cat/myradios/${rig}`, { method: 'DELETE', cache: 'no-store', headers: HEADERS }).catch(() => null);
  const j = r ? await r.json().catch(() => ({})) : {};
  if (!r || !r.ok) { $('rd-setup-note').textContent = j.error || t('cat.setup.no_answer'); return; }
  st.mine = j.radios || [];
  paintMine();
}

async function loadCaps() {
  st.caps = st.form.rig ? ((await getJson(`/api/cat/caps?rig=${st.form.rig}`)).caps || null) : null;
}

async function choosePort(device) {
  st.device = device;
  const p = port();
  st.saved = p ? { ...p.settings } : null;
  st.form = p ? { ...p.settings } : null;
  st.passed = null;                              // a TEST counts for the port it was made on
  facts($('rd-setup-result'), []);
  say(null);
  if (!st.form) return;
  await loadCaps();
  paintRigs();
  paintForm();
}

// -- the actions ------------------------------------------------------------------------------
async function test() {
  const b = $('rd-setup-test');
  b.disabled = true;
  say('cat.setup.testing');
  facts($('rd-setup-result'), []);
  const reply = await postJson('/api/cat/test', { device: st.device, settings: st.form });
  b.disabled = false;
  if (!reply.ok) { failed(reply); return; }
  const r = reply.result || {};
  if (!r.ok) { st.passed = null; paintForm(); say('cat.setup.test_failed', { why: r.error || '' }, 'rd-lock-word'); return; }
  facts($('rd-setup-result'), [
    [t('cat.setup.freq'), `${(r.freq_hz / 1e6).toFixed(6)} ${t('cat.radio.mhz_unit')}`],
    [t('cat.setup.mode'), r.mode || '—'],
    [t('cat.setup.set'), t(r.set_ok ? 'cat.setup.set_ok' : 'cat.setup.set_no'), r.set_ok ? '' : 'rd-lock-word'],
  ]);
  st.passed = { ...st.form };
  paintForm();
  say('cat.setup.test_ok');
}

function failed(reply) {
  $('rd-setup-note').textContent = reply.error || t('cat.setup.no_answer');
  $('rd-setup-note').className = 'rd-hint rd-lock-word';
}

async function connect() {
  const f = st.form, chosen = (st.rigs || []).find((r) => r.rig === f.rig), was = connected();
  $('rd-setup-connect').disabled = true;
  let reply = await postJson('/api/hardware/params', { device: st.device, params: { ...f, rig_name: f.rig ? S.rigName(chosen) || `Hamlib ${f.rig}` : '' } });
  if (reply.ok && f.rig && !was) reply = await postJson('/api/hardware/connect', { device: st.device, port: 'cat', service: 'cat' });
  if (!reply.ok) { failed(reply); paintForm(); return; }
  const passed = st.passed;
  await loadPorts();
  await choosePort(st.device);
  st.passed = S.same(passed, st.form) ? passed : null;
  paintForm();
  say(!f.rig ? 'cat.setup.released' : was ? 'cat.setup.applied' : 'cat.setup.connected');
  if (st.onSaved) st.onSaved(f.rig ? st.device : null);          // RADIO shows it starting, behind the drawer
}

async function save() {
  const f = st.form, chosen = (st.rigs || []).find((r) => r.rig === f.rig);
  $('rd-setup-save').disabled = true;
  const reply = await postJson('/api/cat/myradios', { radio: { ...f, name: S.rigName(chosen) || `Hamlib ${f.rig}` } });
  if (!reply.ok) { failed(reply); paintForm(); return; }
  await loadMine();
  paintForm();
  say('cat.setup.saved', { name: reply.radio.name });
}

async function loadPorts() {
  st.ports = S.orderPorts((await getJson('/api/cat/ports')).ports || []);
  st.device = S.pickPort(st.ports, null, st.device);
  paintPorts();
}

// -- the drawer -------------------------------------------------------------------------------
export function mount(root, onSaved) {
  st.root = root;
  st.onSaved = onSaved;
  $('rd-setup-baud').replaceChildren(...S.BAUDS.map((b) => option(b, String(b))));
  $('rd-setup-serial').replaceChildren(...S.SERIALS.map((x) => option(x, x)));
  $('rd-setup-handshake').replaceChildren(...Object.entries(HANDSHAKE).map(([x, key]) => option(x, t(key))));
  $('rd-setup-close').addEventListener('click', close);
  $('rd-setup-port').addEventListener('change', (e) => choosePort(e.target.value));
  $('rd-setup-find').addEventListener('input', paintRigs);
  $('rd-setup-rig').addEventListener('change', async (e) => {
    st.form.rig = Number(e.target.value) || 0;
    await loadCaps();
    st.form = S.forRig(st.form, st.form.rig, st.caps);
    facts($('rd-setup-result'), []);
    say(null);
    paintForm();
  });
  const field = (id, key, read = (v) => v) => $(id).addEventListener('change', (e) => { st.form[key] = read(e.target.value); say(null); paintForm(); });
  field('rd-setup-baud', 'baud', Number);
  field('rd-setup-serial', 'serial');
  field('rd-setup-handshake', 'handshake');
  field('rd-setup-civ', 'civ', (v) => v.trim());
  $('rd-setup-ptt').addEventListener('click', (e) => {
    const b = e.target.closest('[data-v]');
    if (b) { st.form.ptt = b.dataset.v; say(null); paintForm(); }
  });
  $('rd-setup-more').addEventListener('click', () => {
    const more = $('rd-setup-extra');
    more.hidden = !more.hidden;
    $('rd-setup-more').textContent = t(more.hidden ? 'cat.setup.more' : 'cat.setup.less');
  });
  $('rd-mine').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (b && b.dataset.load) loadRadio(Number(b.dataset.load));
    else if (b && b.dataset.forget) forgetRadio(b, Number(b.dataset.forget));
  });
  $('rd-setup-test').addEventListener('click', test);
  $('rd-setup-connect').addEventListener('click', connect);
  $('rd-setup-save').addEventListener('click', save);
  keepWidest($('rd-setup-connect'), ['cat.setup.connect', 'cat.setup.apply']);
}

/** Open on a device (RADIO's chosen radio), else on the first port. */
export async function open(device) {
  $('rd-setup').hidden = false;
  if (!st.rigs) st.rigs = (await getJson('/api/cat/rigs')).rigs || [];
  await loadPorts();
  st.device = S.pickPort(st.ports, device, st.device);
  paintPorts();
  loadMine();
  await choosePort(st.device);
}

/** The bar's SETUP: opens the drawer, or closes it when open. */
export function toggle(device) {
  if ($('rd-setup').hidden) open(device); else close();
}

export function close() {
  $('rd-setup').hidden = true;
}
