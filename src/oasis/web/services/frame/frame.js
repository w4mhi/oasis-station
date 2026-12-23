// A service's own web UI (Web SSH, GrayWolf) framed under the header bar, so
// HOME is always on screen. /services/frame/?card=<id>: port and name from that
// masthead card (configuration/core/layout.json); host and scheme from this page.

import { ready as textsReady, t } from '/js/texts.js';

const id = new URLSearchParams(location.search).get('card') || '';

async function card() {
  try {
    const res = await fetch('/api/layout', { cache: 'no-store' });
    return ((await res.json()).service_cards || []).find((c) => c.id === id) || null;
  } catch (_) {
    return null;
  }
}

// Opened by OPEN in a tab of its own: HOME closes it. Reached any other way,
// HOME is a link to the station.
const home = document.querySelector('.ph-home');
if (home && window.opener) {
  home.addEventListener('click', (ev) => {
    ev.preventDefault();
    window.close();
    // A browser that refuses to close it: the station, in this tab.
    setTimeout(() => { if (!window.closed) location.assign('/'); }, 300);
  });
}

await textsReady();
const c = await card();
const title = c ? c.title : t('layout.service.open');
document.getElementById('frame-title').textContent = title;
document.getElementById('frame-doc-title').textContent = title;
const term = document.getElementById('term');
term.title = title;
if (c && c.open_port) {
  // A fresh address every time: a browser answers a port from its cache, even
  // another server's old page. The service ignores the parameter.
  term.src = `${location.protocol}//${location.hostname}:${c.open_port}/?oasis=${Date.now()}`;
  term.addEventListener('load', () => term.focus());
}
