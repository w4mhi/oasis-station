// An APRS station's popup ends with its path and its track (old oasis's):
// SHOW PATH draws the RF path its last packet took, SHOW TRACK where it has
// been over the list's window; each says what it found, and is a toggle: filled
// while it is drawn, its word never changing (so the row keeps its width). A hazard adds MARK CLEARED (station-wide, until it reports
// again). Aircraft have their trails instead. Every popup ends with TRACK
// (station-wide: the TRAFFIC list's tracking).

import { t } from '/js/texts.js';
import { callOf } from '../list/list-model.js';
import { track, untrack } from '../list/track.js';

function status(text) {
  const p = document.createElement('div');
  p.className = 'tm-pop-status';
  p.textContent = text;
  p.hidden = !text;
  return p;
}

function button(on, key, act) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'sbtn nav';
  b.setAttribute('aria-pressed', String(on));
  b.textContent = t(key);
  b.addEventListener('click', act);
  return b;
}

// TRACK: filled while the station is tracked. Tracked by a pattern, a press
// leaves this one callsign out of it.
function trackButton(r, pattern) {
  const b = document.createElement('button');
  const wild = !!pattern && pattern.includes('*');
  b.type = 'button';
  b.className = 'sbtn nav';
  b.setAttribute('aria-pressed', String(!!pattern));
  b.textContent = t('traffic.track.add');
  b.title = wild ? t('traffic.track.by_pattern', { pattern }) : t('traffic.track.box_tip');
  b.addEventListener('click', () => { b.disabled = true; (pattern ? untrack : track)(callOf(r)); });
  return b;
}

// overlay: ./overlay.js; hazard: the row is a hazard; close(): the popup; tracked: the
// pattern that tracks the row, or null. An aircraft has TRACK alone.
export function buttons(r, overlay, { hazard = false, close = () => {}, tracked = null } = {}) {
  const box = document.createElement('div');
  box.className = 'tm-pop-actions';
  const row = document.createElement('div');
  row.className = 'tm-pop-btns';
  if (r.type !== 'station' && r.type !== 'object') {
    row.append(trackButton(r, tracked));
    box.append(row);
    return box;
  }
  const s = overlay.state(r.key);
  box.append(status(s.pathStatus), status(s.trackStatus));
  row.append(button(s.path, 'traffic.map.path.show', () => overlay.togglePath(r.key)),
    button(s.track, 'traffic.map.track.show', () => overlay.toggleTrack(r.key)),
    trackButton(r, tracked));
  if (hazard) {
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.className = 'sbtn cancel';
    clear.title = t('traffic.map.cleared.tip');
    clear.textContent = t('traffic.map.cleared.mark');
    clear.addEventListener('click', async () => {
      clear.disabled = true;
      try {
        await fetch('/api/traffic/cleared', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
          body: JSON.stringify({ key: r.key, heard_at: r.heard_at }) });
      } catch (_) { /* the station stays: nothing was cleared */ }
      close();
    });
    row.append(clear);
  }
  box.append(row);
  return box;
}
