// The CORE tile (status.js hands it system.status's core rows): how many of
// its rows are up on the face, each row in the drawer, and the station's units
// (the face's marker; the drawer's UNITS changes them).

import { language, t } from '/js/texts.js';
import { cardState } from './state.js';
import { STATE_TEXT, coreCard, coreCount, coreHint, coreRow } from './core-model.js';
import { getJson, sendJson } from './api.js';

const $ = (id) => document.getElementById(id);
const text = (id, s) => { const el = $(id); if (el) el.textContent = s; };
// The server's state words are codes; the operator reads them in the station's language.
const stateText = (code) => (STATE_TEXT[code] ? t(STATE_TEXT[code]) : code);
const UNITS_TEXT = { imperial: 'station.units.imperial', metric: 'station.units.metric' };
const unitsText = (u) => (UNITS_TEXT[u] ? t(UNITS_TEXT[u]).toLocaleUpperCase(language()) : '—');

export function paintCore(core) {
  Object.entries(core).forEach(([id, c]) => {
    // A row not installed reads "—", its state in the tooltip: the value column never fits "NOT INSTALLED".
    const row = coreRow(c);
    document.querySelectorAll(`.core-row-${id}`).forEach((el) => {
      el.classList.toggle('absent', row.dim);
      el.title = row.title ? t(row.title) : '';
    });
    $(`core-dot-${id}`).className = `svc-dot ${row.cls}`;
    text(`core-${id}-engine`, c.engine || '');
    text(`core-sub-${id}`, c.state === 'NOT INSTALLED' ? '\u2014' : row.version || stateText(c.state));
  });
  // The marker: the rows that count, by their short ids (flask · wsgi · gpsd · aprs).
  text('core-mark', Object.entries(core).filter(([, c]) => !coreRow(c).dim).map(([id]) => id).join(' · ') || '—');
  // The first warning said under the rows, where a touch screen shows it (a tooltip it never does).
  const hint = coreHint(core);
  const line = $('core-hint');
  if (line) { line.hidden = !hint; line.textContent = hint ? t(hint) : ''; }
  const { n, of } = coreCount(core);
  text('core-face', of ? t('layout.core.face', { n, of }) : '—');
  cardState($('clk-placeholder'), coreCard(core));
}

// The units: the station's (GET /api/station), changed by the drawer's UNITS; the
// GPS tile's altitude and the CPU's temperature follow (oasis:units).
export async function startUnits() {
  let units;
  try { units = (await getJson('/api/station')).values.units; } catch (_) { units = 'imperial'; }
  const show = () => { text('units-val', unitsText(units)); text('units-face', unitsText(units)); };
  show();
  $('core-units').addEventListener('click', async () => {
    try {
      units = (await sendJson('PUT', '/api/station', { units: units === 'metric' ? 'imperial' : 'metric' })).values.units;
      show();
      document.dispatchEvent(new CustomEvent('oasis:units', { detail: units }));
    } catch (_) { /* the station keeps its setting */ }
  });
  return units;
}
