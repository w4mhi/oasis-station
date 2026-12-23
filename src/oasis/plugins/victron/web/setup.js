// The battery's section in Setup: the sensor (DISCOVER lists the Victron devices
// heard nearby; one is picked, never typed), its Instant Readout key (as
// GrayWolf's password: saved, never shown again), the battery's chemistry and
// the thresholds the safety service acts on (the chemistry's, unless changed).
// TEST reads the sensor once with what is saved. The battery clock (oasis-safety's,
// once the first reading came): when this battery went on, set here (the station
// PIN is Setup's); System Health shows it read only.

import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { onBattery } from '/layout/battery-model.js';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const TEST_TEXT = { ok: 'victron.test.ok', wrong_key: 'victron.test.wrong_key', not_heard: 'victron.test.not_heard',
  not_battery: 'victron.test.not_battery', unconfigured: 'victron.test.unconfigured' };
const VOLTS = ['low', 'critical', 'floor'];

async function call(method, url, body) {
  const r = await fetch(url, method === 'GET' ? { cache: 'no-store' }
    : { method, headers: HEADERS, body: body ? JSON.stringify(body) : undefined });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

export async function mount(root) {
  const $ = (id) => root.querySelector(`#vic-${id}`);
  const note = (text, cls = '') => { $('msg').textContent = text; $('msg').className = `vic-msg ${cls}`; };
  let d;
  try { d = await call('GET', '/api/victron/settings'); } catch (e) { note(e.message, 'err'); return; }
  const st = { sensor: d.sensor, chemistry: d.chemistry };

  const showSensor = () => {
    $('sensor-val').textContent = st.sensor ? (st.name ? `${st.name} · ${st.sensor}` : st.sensor) : t('victron.setup.no_sensor');
  };
  const keyHint = (set) => { $('key').placeholder = t(set ? 'victron.setup.key_kept' : 'victron.setup.key_hint'); };
  // The thresholds shown: the operator's own, else the chemistry's (a placeholder, so RESET is to leave it empty).
  const showVolts = (own) => {
    const chem = d.chemistries[st.chemistry];
    VOLTS.forEach((k) => {
      $(k).value = own && own[k] != null ? own[k] : '';
      $(k).placeholder = chem[k].toFixed(1);
    });
  };
  const showChem = () => {
    $('chem').innerHTML = `<span class="seg con-seg">${Object.entries(d.chemistries).map(([k, c]) =>
      `<button type="button" data-chem="${esc(k)}" aria-pressed="${k === st.chemistry}">${esc(c.name)}</button>`).join('')}</span>`;
  };
  showSensor();
  keyHint(d.key_set);
  showChem();
  showVolts(d);
  if (!d.sensor || !d.key_set) note(t('victron.setup.todo'));

  $('chem').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-chem]');
    if (!b) return;
    st.chemistry = b.dataset.chem;
    showChem();
    showVolts(null);                       // a new battery: its own defaults
  });

  $('discover').addEventListener('click', async () => {
    $('discover').disabled = true;
    note(t('victron.setup.listening'));
    try {
      const out = await call('POST', '/api/victron/discover');
      const box = $('found');
      box.hidden = false;
      box.innerHTML = out.devices.length ? out.devices.map((v) => `<button type="button" class="vic-dev" data-mac="${esc(v.mac)}"`
        + ` data-name="${esc(v.name || v.mac)}" title="${esc(v.mac)}"><span class="vic-dev-name">${esc(v.name || v.mac)}</span>`
        + `<span class="vic-dev-meta">${esc(v.model)} · ${esc(String(v.rssi))} dBm</span></button>`).join('')
        : `<span class="vic-hint">${esc(t('victron.setup.none_found'))}</span>`;
      note(out.devices.length ? t('victron.setup.pick') : '');
    } catch (e) { note(e.message, 'err'); }
    $('discover').disabled = false;
  });
  $('found').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-mac]');
    if (!b) return;
    st.sensor = b.dataset.mac;
    st.name = b.dataset.name;
    showSensor();
    $('found').hidden = true;
    note(t('victron.setup.picked'));
  });

  const save = async () => {
    const body = { sensor: st.sensor, chemistry: st.chemistry };
    if ($('key').value.trim()) body.secret_key = $('key').value.trim();
    VOLTS.forEach((k) => { body[k] = $(k).value === '' ? null : Number($(k).value); });
    const out = await call('PUT', '/api/victron/settings', body);
    $('key').value = '';
    keyHint(out.key_set);
    document.dispatchEvent(new CustomEvent('setup:changed'));      // Setup asks again what is missing
    return out;
  };
  $('save').addEventListener('click', async () => {
    $('save').disabled = true;
    try {
      const out = await save();
      note(t(out.sensor && out.key_set ? 'victron.setup.saved' : 'victron.setup.todo'), out.sensor && out.key_set ? 'ok' : '');
    } catch (e) { note(e.message, 'err'); }
    $('save').disabled = false;
  });
  $('reset').addEventListener('click', () => { showVolts(null); note(t('victron.setup.reset_done')); });
  clock(root, $, note);
  $('test').addEventListener('click', async () => {
    $('test').disabled = true;
    note(t('victron.setup.listening'));
    try {
      const out = await call('POST', '/api/victron/test');
      note(t(TEST_TEXT[out.result] || TEST_TEXT.not_heard, { volts: out.volts, rssi: out.rssi }), out.result === 'ok' ? 'ok' : 'err');
    } catch (e) { note(e.message, 'err'); }
    $('test').disabled = false;
  });
}

// The battery clock: shown once oasis-safety has a start; SET takes the date and time, NOW is a battery just put on.
function clock(root, $, note) {
  const pad = (n) => String(n).padStart(2, '0');
  let since = null;
  let typed = false;                                 // the fields are left alone once someone types in them
  const off = subscribe('safety.battery', (env) => {
    if (!root.isConnected) { off(); return; }
    since = (env.data || {}).since ?? null;
    $('clock').hidden = since == null;
    if (since == null) return;
    const on = onBattery(since);
    $('clock-on').textContent = t(on.key, on.vars);
    if (typed) return;
    const d = new Date(since * 1000);
    $('clock-date').value = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    $('clock-time').value = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  });
  ['clock-date', 'clock-time'].forEach((id) => $(id).addEventListener('input', () => { typed = true; }));
  const send = async (body) => {
    try {
      await call('POST', '/api/safety/battery-clock', body);
      typed = false;
      note(t('victron.setup.clock_saved'), 'ok');
    } catch (e) { note(e.message, 'err'); }
  };
  $('clock-set').addEventListener('click', () => {
    const at = new Date(`${$('clock-date').value}T${$('clock-time').value}`).getTime() / 1000;
    if (Number.isNaN(at)) { note(t('victron.setup.clock_bad'), 'err'); return; }
    send({ since: at });
  });
  $('clock-now').addEventListener('click', () => send({}));
}
