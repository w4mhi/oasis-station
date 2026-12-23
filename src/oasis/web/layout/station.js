// The station's callsign and grid (in the clock; a click edits them), this
// host's address and name (the network tile), and the version under OASIS.

import { t } from '/js/texts.js';
import { getJson } from './api.js';
import { edit } from './station-edit.js';

function paint(values) {
  document.getElementById('my-callsign').textContent = values.callsign || 'N0CALL';
  document.getElementById('compact-call').textContent = values.callsign || 'N0CALL';
  document.getElementById('my-grid').textContent = values.grid || '—';
}

export async function start() {
  const ip = document.getElementById('host-ip');          // the network tile: none in portable
  if (ip) ip.textContent = location.hostname;
  let values = {};
  try {
    values = (await getJson('/api/station')).values;
    paint(values);
  } catch (_) {
    // No data directory yet (not installed): keep N0CALL showing.
  }
  document.getElementById('callsign-pill').addEventListener('click', async (ev) => {
    ev.stopPropagation();                 // in the clock: not its colour change
    values = await edit(values);
    paint(values);
  });
  try {
    const info = await getJson('/api/version');
    const name = document.getElementById('host-name');
    if (name) name.textContent = info.hostname || '';
    document.getElementById('brand-ver').textContent = `v${info.disk || info.version}`;      // the code this page loaded
  } catch (_) { /* leave blank */ }
}
