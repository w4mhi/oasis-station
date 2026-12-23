// The map picker: the Map card shows the map drawn; clicking it opens every
// map the station can draw, by source (GrayWolf's regions, the station's
// own data/maps/, a USB drive), read again each time it opens so a stick
// plugged in since shows. A map is uploaded from this browser into
// data/maps/ (PUT /api/maps/station/<name>.pmtiles), with its progress.

import { t } from '/js/texts.js';
import { listRegions, remember } from './basemap.js';
import { mapName } from './map-model.js';

const SOURCE_TEXT = { graywolf: 'traffic.map.source.graywolf', station: 'traffic.map.source.station', usb: 'traffic.map.source.usb' };
const EMPTY_TEXT = { graywolf: 'traffic.map.empty.graywolf', station: 'traffic.map.empty.station', usb: 'traffic.map.empty.usb' };
const GROUP_TEXT = { state: 'traffic.map.gw.state', country: 'traffic.map.gw.country' };
const WARN_TEXT = { other: 'traffic.map.region.not_omt', unreadable: 'traffic.map.region.unreadable' };

const mb = (bytes) => (bytes >= 1048576 ? `${Math.round(bytes / 1048576)} MB` : `${Math.max(1, Math.round(bytes / 1024))} kB`);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};

// What a map is, under its name: its source, GrayWolf's folder or the drive, its size.
function meta(r) {
  const gw = r.group ? (GROUP_TEXT[r.group] ? t(GROUP_TEXT[r.group]) : r.group) : t('traffic.map.gw.world');
  const where = r.source === 'graywolf' ? gw : r.source === 'usb' ? r.group : '';
  return [t(SOURCE_TEXT[r.source]), where, mb(r.size || 0)].filter(Boolean).join(' · ');
}

function row(r, current) {
  const b = el('button', `tm-region${r.usable ? '' : ' tm-region-bad'}`);
  b.type = 'button';
  b.dataset.value = r.value;
  b.disabled = !r.usable;
  b.setAttribute('aria-pressed', String(r.value === current));
  b.append(el('span', 'tm-region-name', r.label || r.name), el('span', 'tm-region-meta', meta(r)));
  if (!r.usable) b.append(el('span', 'tm-region-warn', t(WARN_TEXT[r.kind] || WARN_TEXT.other)));
  return b;
}

// card: the Map card's body; dialog: the picker; onPick(region) when one is chosen.
export function createPicker({ card, dialog, current, onPick }) {
  let regions = [];
  let chosen = current;
  const list = dialog.querySelector('.tm-pick-list');
  const status = dialog.querySelector('.tm-pick-status');
  const file = dialog.querySelector('.tm-pick-file');

  function paintCard() {
    card.textContent = '';
    const now = regions.find((r) => r.value === chosen?.value) || chosen;
    const b = now ? row({ ...now, usable: true }, now.value) : el('button', 'sbtn nav', t('traffic.map.choose'));
    b.type = 'button';
    b.title = t('traffic.map.choose_tip');
    b.addEventListener('click', open);
    card.append(b);
  }

  function paintList() {
    list.textContent = '';
    ['graywolf', 'station', 'usb'].forEach((source) => {
      const mine = regions.filter((r) => r.source === source);
      const group = el('section', 'tm-pick-group');
      group.append(el('h3', 'tm-pick-head', t(SOURCE_TEXT[source])));
      if (mine.length) mine.forEach((r) => group.append(row(r, chosen?.value)));
      else group.append(el('p', 'map-empty', t(EMPTY_TEXT[source])));
      list.append(group);
    });
  }

  async function refresh() {
    regions = await listRegions();
    paintList();
    paintCard();
    return regions;
  }

  async function open() {
    status.textContent = '';
    if (!dialog.open) dialog.showModal();
    await refresh();
  }

  function say(text, cls = '') {
    status.className = `tm-pick-status ${cls}`;
    status.textContent = text;
  }

  // The body is the file itself; XHR, not fetch, for the upload's progress.
  function upload(f, replace = false) {
    const name = mapName(f.name);
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', `/api/maps/station/${encodeURIComponent(name)}.pmtiles${replace ? '?replace=1' : ''}`);
    xhr.setRequestHeader('X-OASIS-Request', '1');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.addEventListener('progress', (e) => {
      if (e.lengthComputable) say(t('traffic.map.upload.progress', { name, pct: Math.floor((100 * e.loaded) / e.total) }));
    });
    xhr.addEventListener('load', async () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch (_) { /* not JSON: the status says it */ }
      if (xhr.status === 409 && body.code === 'maps.exists') {
        say(t('traffic.map.upload.exists', { name }), 'warn');
        const again = el('button', 'sbtn ok', t('traffic.map.upload.replace'));
        again.type = 'button';
        again.addEventListener('click', () => upload(f, true));
        status.append(' ', again);
        return;
      }
      if (xhr.status !== 200) { say(t('traffic.map.upload.failed', { why: body.error || xhr.status }), 'bad'); return; }
      say(t('traffic.map.upload.done', { name }), 'good');
      await refresh();
      const made = regions.find((r) => r.source === 'station' && r.name === name);
      if (made?.usable) pick(made);
    });
    xhr.addEventListener('error', () => say(t('traffic.map.upload.failed', { why: t('traffic.map.upload.lost') }), 'bad'));
    xhr.send(f);
  }

  function pick(r) {
    chosen = r;
    remember(r.value);
    paintList();
    paintCard();
    onPick(r);
  }

  list.addEventListener('click', (ev) => {
    const b = ev.target.closest('.tm-region');
    if (!b || b.disabled) return;
    pick(regions.find((r) => r.value === b.dataset.value));
    dialog.close();
  });
  dialog.querySelector('.tm-pick-close').addEventListener('click', () => dialog.close());
  dialog.querySelector('.tm-pick-refresh').addEventListener('click', refresh);
  dialog.querySelector('.tm-pick-upload').addEventListener('click', () => file.click());
  file.addEventListener('change', () => { if (file.files[0]) upload(file.files[0]); file.value = ''; });
  dialog.addEventListener('click', (ev) => { if (ev.target === dialog) dialog.close(); });     // outside the box

  return { set(list_) { regions = list_; paintCard(); } };
}
