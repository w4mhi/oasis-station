import { apply, t } from '/js/texts.js';
import { subscribe, onStatus } from '/js/events.js';
import { keepWidest } from '/js/widest.js';
import { setFold } from '/js/fold.js';
import { confirmPress } from '/js/two-press.js';
import { saveLocal } from '/js/form-backup.js';
import { elapsed } from './model.js';
import { labels, utc, describe } from './entries.js';

const markup = `
<div class="con-card-h">
  <button class="sbtn nav fold-btn" id="ij-toggle" aria-expanded="false" aria-controls="ij-rows"></button>
  <b data-text="eoc.log"></b>
  <span id="ij-name"></span><time id="ij-time"></time><span id="ij-watch"></span>
  <button class="sbtn nav" id="ij-new" aria-expanded="false" aria-controls="ij-start" data-text="eoc.new"></button>
  <form id="ij-note">
    <select data-aria-label="eoc.category">
      <option value="note" data-text="eoc.note"></option>
      <option value="watch" data-text="eoc.watch"></option>
    </select>
    <input type="text" required maxlength="500" data-placeholder="eoc.note" data-aria-label="eoc.note">
    <button class="sbtn ok" data-text="eoc.record"></button>
  </form>
  <div class="ij-download">
    <select id="ij-format" data-aria-label="eoc.export_format">
      <option value="json" data-text="eoc.json"></option>
      <option value="txt" data-text="eoc.txt"></option>
    </select>
    <button class="sbtn nav" id="ij-export" data-text="eoc.export"></button>
  </div>
</div>
<form id="ij-start" hidden>
  <input required maxlength="80" data-placeholder="eoc.incident" data-aria-label="eoc.incident">
  <button class="sbtn ok" data-text="eoc.start"></button>
  <span data-text="eoc.archive"></span>
</form>
<div id="ij-alert" role="alert" hidden><span></span> <button class="sbtn nav" data-text="eoc.refresh"></button></div>
<div id="ij-rows" hidden></div>`;

export function mount(slot) {
  slot.className = 'ij-log';
  slot.innerHTML = markup;
  apply(slot);
  const at = id => slot.querySelector('#ij-' + id);
  const toggle = at('toggle'), rows = at('rows'), start = at('start'), note = at('note');
  const submit = start.querySelector('button'), launch = at('new');
  let events = [], seq = 0, active = 0, skew = 0, pending, busy = false, loaded = false;
  let reads = Promise.resolve();
  setFold(toggle, false);
  function disarm() {
    delete submit.dataset.armed;
    submit.textContent = t('eoc.start');
  }
  function open(value) {
    start.hidden = !value;
    launch.setAttribute('aria-expanded', String(value));
    disarm();
    if (value) {
      keepWidest(submit, ['eoc.start', 'eoc.confirm']);
      start.querySelector('input').focus();
    }
  }
  function message(text = '') {
    at('alert').hidden = !text;
    at('alert').querySelector('span').textContent = text;
  }
  function controls() {
    launch.disabled = !loaded || busy;
    for (const el of start.elements) el.disabled = launch.disabled;
    for (const el of note.elements) el.disabled = !active || launch.disabled;
    at('format').disabled = at('export').disabled = !active || !loaded;
  }
  function clock() {
    at('time').textContent = events.length ? elapsed(Date.now() / 1000 + skew - events[0].at) : '';
  }
  function draw() {
    at('name').title = at('name').textContent = events[0]?.text || t('eoc.none');
    clock();
    const acknowledged = new Set(events.filter(e => e.kind === 'ack').map(e => e.ref));
    const watch = events.filter(e => e.kind === 'watch' && !acknowledged.has(e.seq));
    at('watch').textContent = watch.length ? t('eoc.watch') + ' ' + watch.length : '';
    if (rows.hidden) return;
    rows.replaceChildren();
    for (const e of [...events].reverse()) {
      const row = document.createElement('div');
      for (const text of [utc(e.at), t(labels[e.kind]), e.author, describe(e)]) {
        const span = document.createElement('span');
        span.textContent = text;
        row.append(span);
      }
      if (e.kind === 'watch' && !acknowledged.has(e.seq)) {
        const button = document.createElement('button');
        button.className = 'sbtn nav';
        button.textContent = t('eoc.ack');
        button.onclick = () => save({ kind: 'ack', ref: e.seq, text: e.text });
        row.append(button);
      }
      rows.append(row);
    }
  }
  function refresh() {
    reads = reads.then(async () => {
      const response = await fetch('/api/eoc?since=' + seq, { cache: 'no-store' });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error();
      if (active !== data.start || data.seq < seq) {
        if (loaded && !busy) message(t('eoc.switched'));
        active = data.start;
        events = [];
        pending = null;
        note.reset();
        start.reset();
        open(false);
      }
      if (data.seq !== seq) disarm();
      seq = data.seq;
      skew = data.now - Date.now() / 1000;
      events.push(...data.events);
      loaded = true;
      controls();
      draw();
    }).catch(() => {
      loaded = false;
      controls();
      message(t('eoc.failed'));
    });
    return reads;
  }
  async function save(event, form) {
    if (!loaded || busy || !event.text) return;
    busy = true;
    controls();
    message();
    const key = JSON.stringify(event);
    if (pending?.key !== key) {
      const token = Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
      pending = { key, body: JSON.stringify({ ...event, seq, token }) };
    }
    try {
      const response = await fetch('/api/eoc/event', { method: 'POST', body: pending.body,
        headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' } });
      const result = await response.json();
      pending = null;
      if (response.ok && result.ok) {
        form?.reset();
        if (event.kind === 'start') open(false);
      } else message(result.error || t('eoc.failed'));
      await refresh();
    } catch { message(t('eoc.retry')); }
    finally { busy = false; controls(); }
  }
  toggle.onclick = () => {
    rows.hidden = !rows.hidden;
    setFold(toggle, !rows.hidden);
    draw();
  };
  launch.onclick = () => open(start.hidden);
  start.oninput = disarm;
  start.onsubmit = e => {
    e.preventDefault();
    if (active && !confirmPress(submit, t('eoc.confirm'), disarm)) return;
    return save({ kind: 'start', text: start.querySelector('input').value.trim() }, start);
  };
  note.onsubmit = e => {
    e.preventDefault();
    return save({ kind: note.querySelector('select').value, text: note.querySelector('input').value.trim() }, note);
  };
  at('export').onclick = () => {
    const file = 'eoc-' + active;
    if (at('format').value === 'txt') {
      const lines = events.map(e => [new Date(e.at * 1000).toISOString(), t(labels[e.kind]), e.author, describe(e)].join(' · '));
      saveLocal(file + '.txt', lines.join('\n') + '\n', 'text/plain;charset=utf-8');
    } else saveLocal(file + '.json', JSON.stringify(events, null, 2), 'application/json');
  };
  at('alert').querySelector('button').onclick = () => { message(); refresh(); };
  controls();
  subscribe('eoc.changed', e => { if (e.data.seq > seq) refresh(); });
  let first = true;
  onStatus(status => {
    if (!first && status === 'live') refresh();
    first = false;
  });
  setInterval(clock, 1000);
  return refresh();
}
