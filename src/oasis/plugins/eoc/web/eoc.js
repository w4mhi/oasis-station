import { labels, utc, describe } from './entries.js';
import { keepWidest } from '/js/widest.js';
import { setFold } from '/js/fold.js';
import { channelPanel } from './channels.js';
import { ready, t, has, serviceName } from '/js/texts.js';
import { subscribe, onStatus } from '/js/events.js';
import { install } from '/js/access.js';
import { confirmPress } from '/js/two-press.js';
import { gridToLatLon } from '/js/maidenhead.js';
import { saveLocal } from '/js/form-backup.js';
import { mapClick, remember, compose, board, coordinates, elapsed } from './model.js';
import { loadZones, showZones, zoneName, renderMap, locate, mountMap } from './map.js';

const $ = id => document.getElementById(id);
let events = [], seq = 0, start = 0, skew = 0, loaded = false, saving = false;
let stream = 'reconnecting', pending = null, reads = Promise.resolve();
const wall = () => document.body.dataset.pos === 'wall';

let workspace, connecting, resolveMap;
const mapReady = new Promise(resolve => { resolveMap = resolve; });
const view = { traffic: false, trails: 'all' };

async function openWorkspace() {
  if (connecting) return;
  connecting = true;
  try {
    const { connect } = await import('./workspace.js');
    const initial = start;
    workspace = await connect({
      map: mapReady, active: !!start, wall: wall(),
      change(next) {
        if ('traffic' in next) {
          moving = assigning = null;
          disarm();
        }
        Object.assign(view, next);
        draw();
      },
      async follow(row) {
        if (!canFollow(row, board(events))) return;
        await write({ kind: 'follow', text: row.call });
        if (board(events).people.has(row.call)) workspace.participants();
      },
    });
    if (initial !== start) workspace.reset(!!start);
    draw();
  } catch {
    connecting = false;
    error(t('eoc.traffic_error'));
  }
}

function canFollow(row, state) {
  return !wall() && enabled && start && row?.source === 'aprs' && row.type === 'station' && row.call &&
    !state.people.has(row.call) && ![...state.teams.values()].some(team => team.call === row.call);
}

let selection, assigning, moving, overlay, redrawAt = Infinity;
const stationTime = () => Date.now() / 1000 + skew;

function select(kind, item) {
  assigning = moving = null;
  selection = { kind, key: item.text.toUpperCase(), seq: item.seq };
  draw();
}

function click(zone, point) {
  const result = mapClick(wall(), assigning, zone, point);
  if (!result) return;
  if (moving) write({ kind: 'move', ...moving, ...point });
  else if (assigning) write(result);
  else $('coords').value = point.lat.toFixed(5) + ', ' + point.lon.toFixed(5);
}

function expiry() {
  $('expiry').hidden = $('type').value === 'team';
  $('deadline').hidden = $('expiry').hidden || $('expiry').value !== 'utc';
  $('deadline').disabled = $('deadline').hidden || $('type').disabled;
}

function selectionBar(state) {
  const items = { team: state.teams, person: state.people, place: state.places };
  const item = items[selection?.kind]?.get(selection.key);
  $('actions').replaceChildren();
  $('selected').textContent = '';
  if (!item || item.seq !== selection.seq) {
    selection = moving = assigning = null;
    return;
  }
  state.selected = item;
  if (wall()) {
    delete selection.remove;
    return;
  }
  const hint = assigning ? t('eoc.choose') : moving ? t('eoc.moving') : '';
  $('selected').textContent = [item.text, hint, item.lat == null ? '' : item.lat + ', ' + item.lon,
    item.until ? t('eoc.until') + ' ' + new Date(item.until * 1000).toISOString() : ''].filter(Boolean).join(' · ');
  if (hint) {
    $('actions').append(action('eoc.cancel', () => select(selection.kind, item)));
  } else if (selection.kind === 'place') {
    const target = { text: item.text, ref: item.seq };
    const remove = selection.remove ??= action('eoc.remove', () => {
      if (wall() || saving || !loaded || selection?.remove !== remove) return;
      if (confirmPress(remove, t('eoc.confirm'), () => { remove.textContent = t('eoc.remove'); })) {
        write({ kind: 'remove', ...target });
      }
    });
    $('actions').append(action('eoc.move', () => {
      if (wall()) return;
      delete selection.remove;
      moving = target;
      draw();
    }), remove);
  }
}

const reports = new Map(), subscriptions = new Map();
let enabled = false, bus, connection = 'offline', syncing = false, dirty = false;
let armed = '', ages = [], sourceOnline, historyFailed = false;

function disarm() {
  armed = '';
  delete $('send').dataset.armed;
  $('send').textContent = t('eoc.send');
}

function channel(radio) {
  disarm();
  $('direct').hidden = !radio;
  $('message').hidden = radio;
  $('lan').setAttribute('aria-pressed', String(!radio));
  $('radio').setAttribute('aria-pressed', String(radio));
}

function options(id, teams, key, label) {
  const select = $(id), before = select.value;
  select.replaceChildren(new Option(t(id === 'target' ? 'eoc.team' : 'eoc.destination'), ''));
  for (const team of teams) select.add(new Option(label(team), String(key(team))));
  select.value = before;
  if (!select.value) select.value = '';
  if (before && !select.value) {
    disarm();
    $(id === 'target' ? 'call' : 'body').value = '';
  }
}

function bindings(state) {
  const all = [...state.teams.values()];
  const linked = all.filter(team => team.call);
  $('binding').hidden = !enabled || !all.some(team => !team.call);
  document.querySelector('[data-layer="tracks"]').hidden = !enabled || !!workspace;
  $('period').hidden = !enabled || !workspace;
  $('radio').hidden = !enabled || !linked.length;
  if ($('radio').hidden) channel(false);
  options('target', all.filter(team => !team.call), team => team.text, team => team.text);
  options('destination', linked, team => team.binding, team => team.call + ' · ' + team.text);
  const calls = new Set(enabled ? [...linked.map(team => team.call), ...state.people.keys()] : []);
  for (const [call, unsubscribe] of subscriptions) {
    if (calls.has(call) && reports.has(call)) continue;
    unsubscribe();
    subscriptions.delete(call);
    reports.delete(call);
  }
  for (const call of reports.keys()) if (!calls.has(call)) reports.delete(call);
  let added = false;
  for (const call of calls) {
    if (reports.has(call)) continue;
    added = true;
    reports.set(call, new Map());
    historyFor(call);
  }
  if (added) latestHeard();
  subscribeTeams();
}

async function latestHeard() {
  const tracks = new Map(reports);
  if (!tracks.size) return;
  try {
    const response = await fetch('/api/traffic?minutes=4320&type=station', { cache: 'no-store' });
    const data = await response.json();
    let changed = false;
    for (const row of data.stations) {
      if (tracks.get(row.call) === reports.get(row.call) && remember(reports, row)) changed = true;
    }
    if (changed) draw();
  } catch { historyFailed = true; }
}

async function historyFor(call) {
  const track = reports.get(call);
  try {
    const response = await fetch('/api/traffic/records?id=aprs.' + encodeURIComponent(call.toLowerCase()));
    const data = await response.json();
    if (track !== reports.get(call)) return;
    for (const row of data.records) if (row.call === call) remember(reports, row);
    draw();
  } catch { historyFailed = true; }
}

let trafficBus;
function subscribeTeams() {
  if (!trafficBus) return;
  for (const call of reports.keys()) {
    if (subscriptions.has(call)) continue;
    subscriptions.set(call, trafficBus.subscribe('traffic.aprs.' + call.toLowerCase(), e => {
      if (e.data?.call === call && remember(reports, e.data)) draw();
    }));
  }
}

async function connectTraffic() {
  if (bus) return;
  bus = import('/plugins/traffic/bus.js');
  try {
    const { traffic } = await bus;
    trafficBus = traffic;
    subscribeTeams();
    traffic.onStatus(value => {
      connection = value;
      if (value === 'live') historyAll();
    });
  } catch { bus = null; connection = 'offline'; }
}

function historyAll() {
  historyFailed = false;
  latestHeard();
  for (const call of reports.keys()) historyFor(call);
}

async function sync() {
  if (wall() || !enabled || !start) return;
  if (syncing) { dirty = true; return; }
  syncing = true;
  try {
    const r = await fetch('/api/eoc/messages', { cache: 'no-store' });
    const data = await r.json();
    $('availability').textContent = !r.ok ? data.error : sourceOnline === false ? t('eoc.noevents') : '';
    if (data.ok) await refresh();
    if (data.again) dirty = true;
  } catch { $('availability').textContent = t('error.eoc.unavailable'); }
  finally {
    syncing = false;
    if (dirty) { dirty = false; sync(); }
  }
}

function node(tag, css, text) {
  const item = document.createElement(tag);
  item.className = css;
  if (text != null) item.textContent = text;
  return item;
}

function action(label, run) {
  const btn = node('button', 'sbtn nav', t(label));
  btn.type = 'button';
  btn.onclick = run;
  return btn;
}

function error(message = '') {
  $('error').textContent = message;
  $('error').hidden = !message;
}

const inDashboard = window.self !== window.top;

function navigation() {
  if (!inDashboard) return pages().catch(() => error(t('eoc.failed')));
  document.body.classList.add('in-dashboard');
  // The dashboard closes page panels when the operator switches away.
  try {
    const saved = sessionStorage.getItem('oasis.eoc.position');
    const valid = saved === '#track' || [...document.querySelectorAll('#eoc-positions a')].some(a => a.hash === saved);
    if (!location.hash && saved !== '#wall' && valid) {
      history.replaceState(null, '', saved);
    }
  } catch { /* Storage can be disabled. */ }
}

let commsCollapsed = false;

function showComms() {
  const button = $('comms-toggle');
  button.hidden = false;
  $('comms').hidden = commsCollapsed;
  button.setAttribute('aria-expanded', String(!$('comms').hidden));
  button.textContent = t($('comms').hidden ? 'eoc.comms.show' : 'eoc.comms.hide');
}

function setupCommsToggle() {
  const button = $('comms-toggle');
  keepWidest(button, ['eoc.comms.hide', 'eoc.comms.show']);
  button.onclick = () => {
    commsCollapsed = !commsCollapsed;
    if (commsCollapsed) disarm();
    showComms();
  };
}

function position() {
  disarm();
  const legacy = location.hash === '#track';
  if (legacy) {
    commsCollapsed = true;
    history.replaceState(null, '', '#net');
  }
  const links = [...document.querySelectorAll('#eoc-positions a')];
  const chosen = links.find(a => a.hash === location.hash) || links[0];
  for (const a of links) {
    if (a === chosen) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  if (!legacy && document.body.dataset.pos !== chosen.hash.slice(1)) commsCollapsed = false;
  document.body.dataset.pos = chosen.hash.slice(1);
  $('screen').textContent = chosen.textContent;
  if (inDashboard && !wall()) {
    try { sessionStorage.setItem('oasis.eoc.position', chosen.hash); } catch { /* Optional. */ }
  }
  showComms();
  channels.position(document.body.dataset.pos);
  if (wall()) assigning = moving = null;
  if (loaded) draw();
  controls();
}

function setupLogToggle() {
  const button = $('log-toggle'), list = $('log');
  setFold(button, !list.hidden);
  button.onclick = () => {
    list.hidden = !list.hidden;
    setFold(button, !list.hidden);
  };
}

function showStart(open) {
  const form = $('start');
  form.hidden = !open;
  $('new').setAttribute('aria-expanded', String(open));
  if (open) form.querySelector('input').focus();
}

function controls() {
  for (const form of document.querySelectorAll('.eoc form[id]')) {
    for (const input of form.elements) input.disabled = wall() || saving || !loaded || (!start && form.id !== 'start');
  }
  expiry();
  $('overlay').disabled = wall() || saving || !loaded || !start;
  $('new').disabled = wall() || !loaded || saving;
  $('export').disabled = !start;
  $('feed').textContent = t(!loaded ? 'stream.offline' : 'stream.' + stream);
  $('feed').className = 'con-dot ' + (!loaded || stream !== 'live' ? 'warn' : 'up');
}

function clocks() {
  const now = stationTime();
  if (now >= redrawAt) return draw();
  $('tracking').textContent = !enabled ? t('error.eoc.disabled') :
    [t('eoc.aprs.title'), t(`stream.${connection}`), historyFailed ? t('eoc.history') : ''].filter(Boolean).join(' · ');
  for (const [el, team, individual] of ages) {
    const stale = team.lastAprs && now - team.lastAprs >= 900;
    el.textContent = [individual ? null : team.call, team.call && !team.lastAprs ? t('eoc.nofix') : '',
      team.lastAprs ? t('eoc.age') + ' ' + elapsed(now - team.lastAprs) : '', stale ? t('eoc.stale') : '',
      team.fixed ? (team.source === 'voice' ? t('eoc.voiceteam') : team.source.toUpperCase()) + ' · ' + utc(team.fixed) : '']
      .filter(Boolean).join(' · ');
  }
  $('clock').textContent = utc(now) + ' · ' + new Date(now * 1000).toTimeString().slice(0, 5);
  $('log-time').textContent = $('elapsed').textContent = events.length ? elapsed(now - events[0].at) : '—';
}

// Keep the confirmation through live map redraws, never across journal revisions.
const removals = new Map();
function teamRemoval(text) {
  if (removals.has(text)) return removals.get(text);
  const button = action('eoc.remove_team', () => {
    if (wall() || !loaded || saving || removals.get(text) !== button) return;
    if (confirmPress(button, t('eoc.confirm'), () => { button.textContent = t('eoc.remove_team'); })) {
      write({ kind: 'remove_team', text });
    }
  });
  button.className = 'sbtn cancel';
  removals.set(text, button);
  return button;
}

function drawPeople(state) {
  const people = $('people');
  people.replaceChildren();
  $('individuals').hidden = !state.people.size && (!enabled || wall());
  $('people-count').textContent = state.people.size;
  $('follow').hidden = !enabled || wall();
  document.querySelector('[data-layer="person"]').hidden = !enabled && !state.people.size;
  for (const item of state.people.values()) {
    const row = node('div', 'eoc-team');
    row.classList.toggle('sel', state.selected === item);
    row.onclick = e => { if (!e.target.closest('button')) select('person', item); };
    const age = node('span', 'heard');
    ages.push([age, item, true]);
    row.append(node('b', 'name', item.text), age);
    if (!wall()) {
      const buttons = node('div', 'eoc-team-act');
      if (item.lat != null) buttons.append(action('eoc.locate', () => {
        location.hash = 'net';
        select('person', item);
        workspace?.participants();
        locate(item, 'person');
      }));
      buttons.append(action('eoc.unfollow', () => write({ kind: 'unfollow', text: item.text })));
      row.append(buttons);
    }
    people.append(row);
  }
}

function draw() {
  const state = board(events, reports, stationTime(), Number($('period').value));
  state.traffic = view.traffic;
  state.trails = view.trails;
  $('n-msg').textContent = state.messages.length;
  if (!view.traffic) $('n-tracked').textContent = state.teams.size + state.people.size;
  $('picked').hidden = !view.traffic || !canFollow(view.picked, state);
  $('roster').replaceChildren();
  if (!$('roster').hidden) {
    for (const [kind, items] of [['team', state.teams], ['person', state.people], ['place', state.places]]) {
      for (const item of items.values()) {
        const row = node('button', 'sbtn nav', [item.text, item.call === item.text ? '' : item.call,
          item.state ? t(labels[item.state]) : item.type ? t(labels[item.type]) : '',
          item.lat == null ? t('eoc.nofix') : item.lat + ', ' + item.lon].filter(Boolean).join(' · '));
        row.onclick = () => {
          workspace.participants();
          select(kind, item);
          locate(item, kind);
        };
        $('roster').append(row);
      }
    }
  }
  redrawAt = state.redrawAt;
  if (overlay !== state.overlay) {
    overlay = state.overlay;
    assigning = null;
    loadZones(overlay, draw);
  }
  selectionBar(state);
  ages = [];
  bindings(state);
  drawPeople(state);
  $('log-name').textContent = $('incident').textContent = events[0]?.text || t('eoc.none');
  if (!wall() || !view.traffic) $('total').textContent = state.teams.size;
  $('teams').replaceChildren();
  if (wall()) removals.clear();
  for (const team of state.teams.values()) {
    const row = node('div', 'eoc-team');
    row.dataset.state = team.state;
    row.classList.toggle('sel', state.selected === team);
    row.onclick = e => { if (!e.target.closest('button')) select('team', team); };
    row.append(node('b', 'name', team.text), node('span', 'con-dot', t(labels[team.state])));
    if (team.zone) row.append(node('span', 'obj', zoneName(team.zone)));
    if (team.heard) row.append(node('span', 'heard', t('eoc.voice') + ' · ' + utc(team.heard)));
    const buttons = node('div', 'eoc-team-act');
    const age = node('span', 'heard');
    ages.push([age, team]);
    row.append(age);
    if (team.call) {
      buttons.append(action('eoc.unlink', () => write({ kind: 'unlink', text: team.text, call: team.call })));
      if (enabled) buttons.append(action('eoc.direct', () => {
        if (wall()) return;
        location.hash = 'msg';
        channel(true);
        if ($('destination').value !== String(team.binding)) $('body').value = '';
        $('destination').value = team.binding;
        $('body').focus();
      }));
    }
    if (overlay) buttons.append(action('eoc.assign', () => {
      if (wall() || !loaded || saving) return;
      workspace?.participants();
      showZones();
      selection = { kind: 'team', key: team.text.toUpperCase() };
      moving = null;
      assigning = { text: team.text, overlay };
      if (['msg', 'mon'].includes(document.body.dataset.pos)) location.hash = 'net';
      draw();
    }));
    if (team.lat != null) buttons.append(action('eoc.locate', () => {
      if (wall()) return;
      location.hash = 'net';
      select('team', team);
      workspace?.participants();
      locate(team);
    }));
    for (const kind of ['route', 'site', 'free', 'voice']) {
      if (kind !== team.state) buttons.append(action(labels[kind], () => write({ kind, text: team.text })));
    }
    row.append(buttons);
    $('teams').append(row);
    if (!wall()) {
      const fresh = !removals.has(team.text);
      const remove = teamRemoval(team.text);
      buttons.append(remove);
      if (fresh) keepWidest(remove, ['eoc.remove_team', 'eoc.confirm']);
    }
  }
  $('count').textContent = state.watch.size || (loaded ? t('eoc.clear') : '—');
  $('count').className = 'con-badge ' + (state.watch.size ? 'warn' : '');
  $('watch').replaceChildren();
  for (const e of state.watch.values()) {
    const alarm = node('div', 'eoc-alarm warn');
    const buttons = node('div', 'btns');
    buttons.append(action('eoc.ack', () => write({ kind: 'ack', text: e.text, ref: e.seq })));
    alarm.append(node('b', '', utc(e.at) + ' · ' + e.author), buttons, node('span', '', e.text));
    $('watch').append(alarm);
  }
  $('messages').replaceChildren();
  $('log').replaceChildren();
  for (const e of [...events].reverse()) {
    const row = node('div', 'eoc-logrow');
    row.append(node('time', 't', utc(e.at)), node('span', 'k', t(labels[e.kind])),
      node('span', 'w', e.author), node('span', '', describe(e)));
    $('log').append(row);
  }
  for (const e of state.messages.reverse()) {
    const msg = node('div', 'eoc-msg ' + (e.kind === 'direct' ? 'out' : 'in'));
    const who = e.call ? [t(labels[e.kind]), e.call, e.team].join(' · ') : t('eoc.lan') + ' · ' + e.author;
    msg.append(node('time', 't', utc(e.received ?? e.at)), node('b', 'who', who),
      node('span', '', e.status ? t(labels[e.status] || 'eoc.status.unknown') : ''), node('span', 'txt', e.text));
    $('messages').append(msg);
  }
  renderMap(state);
  clocks();
  controls();
}

// Queue snapshots so a delayed response cannot replace a newer incident.
function refresh(reloadZones = false) {
  reads = reads.then(async () => {
    const r = await fetch('/api/eoc?since=' + seq, { cache: 'no-store' });
    const d = await r.json();
    if (!r.ok || !d.ok) throw new Error();
    const changed = start !== d.start;
    const activated = d.aprs && !enabled;
    enabled = d.aprs;
    if (!enabled || changed) {
      reports.clear();
      $('availability').textContent = '';
    }
    if (enabled) connectTraffic();
    if (d.seq !== seq || !enabled) disarm();
    if (changed || reloadZones || !loaded) overlay = undefined;
    if (changed || d.seq < seq) {
      events = [];
      selection = moving = assigning = null;
    }
    if (d.seq !== seq) {
      removals.clear();
      assigning = moving = null;
    }
    if (changed && start) {
      pending = null;
      $('selected').textContent = '';
      for (const form of document.querySelectorAll('.eoc form[id]')) form.reset();
      error(t('eoc.switched'));
    }
    for (const entry of d.events) events.push(entry);
    start = d.start;
    seq = d.seq;
    skew = d.now - Date.now() / 1000;
    if (!loaded || changed) showStart(false);
    if ($('error').textContent === t('eoc.failed')) error();
    loaded = true;
    if (changed) {
      $('period').value = '0';
      workspace?.reset(!!start);
    }
    if (d.traffic) openWorkspace();
    draw();
    if (changed || activated) sync();
  }).catch(() => {
    loaded = false;
    $('count').textContent = '—';
    controls();
    error(t('eoc.failed'));
  });
  return reads;
}

async function write(data, form) {
  if (wall() || saving || !loaded) return;
  saving = true;
  controls();
  error();
  const key = JSON.stringify(data);
  if (pending?.key !== key) {
    const token = Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
    pending = { key, body: JSON.stringify({ ...data, seq, token }) };
  }
  try {
    const r = await fetch('/api/eoc/event', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' }, body: pending.body,
    });
    const result = await r.json();
    pending = null;
    if (r.ok && result.ok) {
      form?.reset();
      if (data.kind === 'move' || data.kind === 'assign') moving = assigning = null;
      if (data.kind === 'start') showStart(false);
    } else error(result.error || t('eoc.failed'));
    await refresh();
    if (['direct', 'link'].includes(data.kind)) sync();
  } catch {
    error(t('eoc.retry'));
  } finally {
    saving = false;
    controls();
  }
}

function submit(id, build) {
  $(id).onsubmit = e => {
    e.preventDefault();
    const text = $(id).querySelector('input,textarea').value.trim();
    if (!text) return error(t('error.eoc.invalid'));
    const data = build(text);
    if (data) write(data, $(id));
  };
}

function services(rows) {
  channels.receiver(rows.some(s => s.id === 'receiver' && s.state === 'active'));
  $('services').replaceChildren();
  for (const s of rows) {
    if (!['receiver', 'aprs', 'aprs-kiss', 'cat', 'winlink', 'winlink-gw', 'nwr'].includes(s.id.split('@')[0])) continue;
    const row = node('div', 'eoc-ch');
    const key = 'state.' + s.state;
    const word = has(key) ? t(key, { service: s.feeder || '—' }) : t('state.unknown');
    row.append(node('b', '', serviceName(s.id) + (s.id.includes('@') ? ' · ' + s.id.split('@')[1] : '')),
      node('span', 'con-dot ' + (s.state === 'active' ? 'up' : ''), word));
    $('services').append(row);
  }
  if (!$('services').childElementCount) $('services').textContent = t('eoc.nofeed');
}

async function pages() {
  const layout = await fetch('/api/layout').then(r => r.json());
  const panels = Array.isArray(layout.panels) ? layout.panels : [];
  const nav = Array.isArray(layout.nav) ? layout.nav : [];
  for (const id of ['netlog', 'survey', 'winlink', 'radio', 'sigint', 'station', 'setup']) {
    const panel = panels.find(p => p.id === id);
    if (!panel) continue;
    const a = node('a', 'sbtn nav eoc-page', panel.title);
    a.href = '/?panel=' + id;
    a.target = '_blank';
    a.rel = 'noopener';
    $('pages').append(a);
  }
  for (const item of nav.find(s => s.key === 'forms')?.items || []) {
    const a = node('a', 'sbtn nav eoc-page', item.label);
    a.href = item.href;
    a.target = '_blank';
    a.rel = 'noopener';
    $('pages').append(a);
  }
}

await ready();
setupCommsToggle();
setupLogToggle();
$('period').onchange = draw;
const channels = channelPanel($('channels'), node, t, keepWidest, n => { $('n-channels').textContent = n; });
install();
navigation();
position();
window.addEventListener('hashchange', () => {
  if (wall() !== (location.hash === '#wall')) location.reload();
  else position();
});
for (const link of document.querySelectorAll('#eoc-positions a')) link.onclick = () => {
  commsCollapsed = false;
  showComms();
};
$('new').onclick = () => showStart($('start').hidden);
$('refresh').onclick = () => { error(); refresh(true).then(() => { historyAll(); sync(); }); };
$('lan').onclick = () => channel(false);
$('radio').onclick = () => channel(true);
$('binding').onsubmit = e => {
  e.preventDefault();
  if ($('target').value) write({ kind: 'link', text: $('target').value, call: $('call').value.trim() }, $('binding'));
};
$('destination').onchange = () => { $('body').value = ''; disarm(); };
$('body').oninput = disarm;
for (const quick of $('direct').querySelectorAll('[type=button]')) quick.onclick = () => {
  disarm();
  $('body').value = quick.textContent;
};
$('direct').onsubmit = e => {
  e.preventDefault();
  if (wall() || saving || !loaded || !enabled || $('direct').hidden) return;
  const team = [...board(events).teams.values()].find(item => item.binding === Number($('destination').value));
  const data = compose(team, $('body').value, wall());
  if (!data) return error(t('eoc.limit'));
  const key = JSON.stringify([seq, data]);
  if (armed !== key) disarm();
  armed = key;
  if (confirmPress($('send'), t('eoc.confirm') + ' · ' + data.call, disarm)) write(data, $('direct'));
};
subscribe('aprs.messages', e => { sourceOnline = e.data.online; sync(); });
$('export').onclick = () => saveLocal('eoc-' + start + '.json', JSON.stringify(events, null, 2), 'application/json');
submit('start', text => {
  const button = $('start').querySelector('button');
  if (start && !confirmPress(button, t('eoc.confirm'), () => { button.textContent = t('eoc.start'); })) return;
  return { kind: 'start', text };
});
submit('follow', text => ({ kind: 'follow', text }));
submit('team', text => ({ kind: 'team', text, type: 'team' }));
submit('message', text => ({ kind: 'message', text }));
submit('note', text => ({ kind: $('category').value, text }));
$('overlay').onchange = () => {
  const text = $('overlay').value;
  $('overlay').value = overlay;
  if (text && text !== overlay) write({ kind: 'overlay', text });
};
$('type').onchange = $('expiry').onchange = expiry;
submit('place', text => {
  const point = coordinates($('coords').value, gridToLatLon);
  if (!point) return error(t('eoc.badcoords'));
  const type = $('type').value;
  if (type === 'team') return { kind: 'team', text, type, ...point };
  const data = { kind: 'place', text, type, ...point };
  if ($('expiry').value === 'utc') {
    data.until = $('deadline').valueAsNumber / 1000;
    if (!(data.until > stationTime())) return error(t('error.eoc.invalid'));
  } else if ($('expiry').value) data.duration = Number($('expiry').value);
  return data;
});
services([]);
subscribe('hardware.services', e => services(e.data || []));
subscribe('eoc.changed', e => { if (e.data.seq > seq) refresh(); });
onStatus(status => {
  stream = status;
  if (status === 'live') refresh(true).then(sync); else services([]);
  controls();
});
refresh();
setInterval(clocks, 1000);
const station = await fetch('/api/station').then(r => r.json()).then(d => d.values || {}).catch(() => ({}));
$('station').textContent = station.callsign || location.hostname;
mountMap(station, { select, click, ready: resolveMap }).catch(() => {
  $('region').textContent = t('eoc.maperror');
  error(t('eoc.maperror'));
});
