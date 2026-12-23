// The index layout's entry point.

import { subscribe } from '/js/events.js';
import { apply as applyTexts, load as loadTexts, t } from '/js/texts.js';
import * as versionMark from '/js/version-mark.js';
import * as updatesMark from '/js/updates-mark.js';
import * as access from '/js/access.js';
import { getJson } from './api.js';
import * as cards from './cards.js';
import * as clock from './clock.js';
import * as data from './data.js';
import * as gps from './gps.js';
import * as header from './header.js';
import * as live from './live.js';
import * as nav from './nav.js';
import * as panels from './panels.js';
import * as rtc from './rtc.js';
import * as safety from './safety.js';
import * as guardian from '/js/guardian.js';
import * as services from './services.js';
import * as station from './station.js';
import * as status from './status.js';
import * as tiles from './tiles.js';

// OASIS in the bar reloads the dashboard: the kiosk's only way (no keyboard, no F5),
// so it shows it (the pointer, the tooltip, a pulse), never a hidden trick.
function brandReload(portable) {
  const btn = document.getElementById('brand-reload');
  btn.title = t('layout.brand.title', { expansion_text: 'layout.brand.expansion' });
  btn.addEventListener('click', () => {
    btn.classList.add('reloading');
    setTimeout(async () => { if (!await versionMark.reload()) btn.classList.remove('reloading'); }, 400);
  });
  // X closes the page: Chromium full screen on the station's screen closes with it (a page the
  // browser opened itself, one entry in its history; in another tab the browser may refuse).
  document.getElementById('brand-close').addEventListener('click', () => window.close());
  // After the version: this page runs old code once the station's is another; then what waits in Setup.
  const slot = document.getElementById('brand-new');
  versionMark.mount(slot, portable ? null : subscribe).then(() => { if (!portable) updatesMark.mount(slot, subscribe); }).catch(() => {});
}

// Plugin masthead items: each is an ES module exporting mount(slot, layout), with
// an optional stylesheet, in the network tile or first in the bar ("slot": "clock", the speaker).
const SLOTS = { clock: 'clk-items' };
// ?listen: the kiosk's second screen (plugins/kiosk/screen2.py); the speaker shows, never speaks.
const LISTEN = new URLSearchParams(location.search).has('listen');
// A plugin that fails to load costs only its own item.
function mastheadItems(doc) {
  doc.masthead.forEach((item) => {
    const slot = document.getElementById(SLOTS[item.slot] || 'masthead-items');
    if (item.css) {
      const css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = item.css;
      document.head.append(css);
    }
    import(item.module).then((m) => m.mount(slot, LISTEN ? { ...doc, listen_only: true } : doc)).catch(() => {});
  });
}

async function boot() {
  // The dashboard is home again: pages' HOME stops going to the kiosk (page-nav.js).
  try { localStorage.removeItem('oasis.home'); } catch (_) { /* nothing kept */ }
  access.install();                  // a write refused for the station PIN asks for it, then goes again
  await loadTexts();
  applyTexts(document);
  clock.start();
  const doc = await getJson('/api/layout');
  brandReload(doc.portable);
  header.start(doc, !panels.displayPanel(doc.panels));
  if (doc.portable) {
    // run-portable: no services, no oasis-state; the clock, the station, the rail, NET LOGGER.
    document.body.classList.add('portable');
    station.start();
    nav.render(doc.nav);
    panels.render(doc.panels, doc.default_panel, doc.groups);
    return;
  }
  cards.render(doc.service_cards);
  station.start();                    // after the tiles: the address and name are the network tile's lines
  tiles.start();
  live.start();
  status.start(doc.service_cards);
  services.start(doc.service_cards);
  gps.start(doc.capabilities);
  rtc.start();
  data.start();
  safety.start();
  guardian.mount(document.getElementById('guardian'));
  nav.render(doc.nav);
  mastheadItems(doc);
  panels.render(doc.panels, doc.default_panel, doc.groups, doc.first_run, doc.capabilities);
}

boot();
