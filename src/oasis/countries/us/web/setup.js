// The US pack's section of the Setup page: how old the FCC licence database
// is, and REFRESH (the pack's install job again, asked to download; minutes).

import { formatDate, language } from '/js/texts.js';

// The US pack is English throughout (not translated): fill {name} placeholders.
const fill = (s, v = {}) => s.replace(/\{(\w+)\}/g, (m, k) => (k in v ? String(v[k]) : m));

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const STALE_DAYS = 30;          // the FCC republishes weekly; a month old is worth a refresh
const JOB_POLL_MS = 2000;       // only while a refresh runs
const $ = (id) => document.getElementById(id);

async function show() {
  const el = $('us-fcc-state');
  let d;
  try { d = await (await fetch('/api/us/fcc/status', { cache: 'no-store' })).json(); } catch (_) { return; }
  if (!d.ok || !d.present) {
    el.textContent = fill('not built yet');
    el.className = 'us-val none';
    return;
  }
  el.textContent = fill('{records} licences, built {date} ({days} d ago)', { records: Number(d.records).toLocaleString(language()),
    date: formatDate(new Date(d.built_at), { year: 'numeric', month: 'short', day: 'numeric' }), days: d.age_days });
  el.className = `us-val${d.age_days > STALE_DAYS ? ' stale' : ''}`;
}

async function refresh() {
  const btn = $('us-fcc-refresh');
  const msg = $('us-fcc-msg');
  btn.disabled = true;
  msg.className = 'us-msg';
  msg.textContent = fill('Downloading and building, several minutes\u2026');
  try {
    const d = await (await fetch('/api/us/fcc/refresh', { method: 'POST', headers: HEADERS, body: '{}' })).json();
    if (!d.ok) throw new Error(d.error || 'refused');
    for (;;) {
      await new Promise((r) => setTimeout(r, JOB_POLL_MS));
      const j = await (await fetch(`/api/setup/jobs/${encodeURIComponent(d.job)}`, { cache: 'no-store' })).json();
      const last = (j.log || '').trim().split('\n').pop();
      if (last) msg.textContent = `${fill('Downloading and building, several minutes\u2026')} ${last}`;
      if (j.state === 'done') {
        msg.textContent = j.result.ok ? fill('Refreshed.') : fill('Refresh failed: {error}', { error: j.result.error });
        if (!j.result.ok) msg.className = 'us-msg err';
        break;
      }
    }
  } catch (err) {
    msg.className = 'us-msg err';
    msg.textContent = fill('Refresh failed: {error}', { error: err.message });
  }
  btn.disabled = false;
  show();
}

async function showRepeaterbook() {
  const el = $('us-rb-state');
  let d;
  try { d = await (await fetch('/api/us/repeaterbook/status', { cache: 'no-store' })).json(); } catch (_) { return; }
  if (!d.ok || !d.present) {
    el.textContent = fill('no file yet: export a CSV for CHIRP from repeaterbook.com and upload it');
    el.className = 'us-val none';
    return;
  }
  el.textContent = fill('{rows} repeaters, from {date}', { rows: d.rows,
    date: formatDate(new Date(d.modified * 1000), { year: 'numeric', month: 'short', day: 'numeric' }) });
  el.className = 'us-val';
}

async function upload(file) {
  const msg = $('us-rb-msg');
  msg.className = 'us-msg';
  try {
    const content = await file.text();
    const r = await fetch('/api/us/repeaterbook', { method: 'POST', headers: HEADERS, body: JSON.stringify({ content }) });
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || `HTTP ${r.status}`);
    msg.textContent = fill('Uploaded: {rows} repeaters.', { rows: d.rows });
  } catch (err) {
    msg.className = 'us-msg err';
    msg.textContent = fill('Upload failed: {error}', { error: err.message });
  }
  showRepeaterbook();
}

export function mount() {
  $('us-fcc-refresh').addEventListener('click', refresh);
  $('us-rb-upload').addEventListener('click', () => $('us-rb-file').click());
  $('us-rb-file').addEventListener('change', (ev) => {
    if (ev.target.files[0]) upload(ev.target.files[0]);
    ev.target.value = '';
  });
  show();
  showRepeaterbook();
}
