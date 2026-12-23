// SETUP's WHAT THIS STATION CAN RUN, under the middle card: each service a
// feature runs with the hardware that can serve it, information only (connecting
// a device to a service is STATION's). Detected hardware lights green (amber:
// detected, the feature that brings it not installed); co-tenant services are
// one row. Below 1600 px wide the chips go to the row's tooltip.

import { onStatus, subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { canRun, joinCotenants } from './setup-model.js';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const $ = (id) => document.getElementById(id);
const STATE_KEYS = { ready: 'setup.canrun.ready', unlocked: 'setup.canrun.unlocked', locked: 'setup.canrun.locked' };
const CHIP_TIPS = { seen: 'setup.canrun.tip.seen', offer: 'setup.canrun.tip.offer', known: 'setup.canrun.tip.known' };
let kinds = [];
let services = [];
let devices = null;          // the page's snapshot, then oasis-state's hardware.devices
let streamed = false;        // the stream has delivered: a snapshot read later is older, never used
let feed = 'reconnecting';

function chip(k) {
  const n = k.count > 1 ? ` ×${k.count}` : '';
  const name = k.labels.length ? k.labels.join(', ') : k.title;
  return `<span class="su-chip" data-hw="${k.state}" title="${esc(t(CHIP_TIPS[k.state]))}">${esc(name)}${n}</span>`;
}

export function render() {
  const c = canRun(services, kinds, devices);
  const rows = joinCotenants(c.rows);
  $('su-cr-sum').textContent = devices === null ? t('setup.canrun.unheard')
    : feed !== 'live' ? t('setup.canrun.feed.reconnecting')
      : t('setup.canrun.sum', { n: c.seen, total: c.kinds, run: rows.filter((r) => r.state !== 'locked').length, all: rows.length });
  $('su-canrun').innerHTML = rows.map((r) => `<div class="su-cr-row" data-cr="${r.state}" title="${esc(r.hw.map((k) => k.title).join(' · '))}">`
    + `<span class="su-cr-n">${esc(r.title)}</span><span class="su-cr-hw">${r.hw.map(chip).join('')}</span>`
    + `<span class="su-cr-st">${esc(t(STATE_KEYS[r.state]))}</span></div>`).join('');
}

export async function load() {
  const r = await fetch('/api/setup/hardware', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  kinds = r.ok && d.ok ? d.hardware : [];
  services = r.ok && d.ok ? d.services : [];
  if (!streamed && r.ok && d.ok && d.devices) devices = d.devices;
}

export function wire() {
  subscribe('hardware.devices', (env) => { devices = env.data || []; streamed = true; render(); });
  onStatus((s) => { feed = s; render(); });
}
