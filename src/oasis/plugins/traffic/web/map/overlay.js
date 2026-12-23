// What the lines show and the controls for them: AUTO-PATH in the header (the
// RF paths of the stations just heard, remembered in this browser), a
// station's own path or track from its popup (SHOW PATH, SHOW TRACK; a track
// covers the list's window), coverage while its card is open (never with
// AUTO-PATH), and the aircraft's trails, always. Nothing is
// polled: a track is read once from the recorder when asked for, and follows
// the station from there.

import { t } from '/js/texts.js';
import { altColor } from '/js/adsb.js';
import { place } from '../list/format.js';
import { autoRows, byCall, coverageOf, createTrails, darken, pathOf, pathsOf, trackOf } from './lines-model.js';
import { COVERAGE, PATHS, TRACK, TRAILS, setData } from './lines.js';

const AUTO_KEY = 'oasis.traffic.map.autoPath';
const FADE_MS = 400;
function stored(key, fallback) {
  try { const v = window.localStorage.getItem(key); return v == null ? fallback : v; } catch (_) { return fallback; }
}
function store(key, value) {
  try { window.localStorage.setItem(key, String(value)); } catch (_) { /* this browser's only */ }
}

// auto: the AUTO-PATH button; coverage: its card (coverage.js); rowOf(key); onStatus(): a popup's buttons changed.
export function createOverlay({ auto, coverage, rowOf, pal, onStatus }) {
  const st = { map: null, auto: stored(AUTO_KEY, '1') !== '0', minutes: 1440,
    path: null, track: null, records: null, status: {}, rows: [], shown: [], now: 0 };
  const trails = createTrails();
  const home = () => (place.lat == null ? null : { lat: place.lat, lon: place.lon });

  const paintAuto = () => auto.setAttribute('aria-pressed', String(st.auto));
  paintAuto();

  function pathStatus(key) {
    const res = pathOf(rowOf(key), byCall(st.rows), home(), place.callsign);
    if (!res) return t('traffic.map.path.unknown');
    if (res.hops) return t('traffic.map.path.hops', { n: res.hops }) + (res.skipped ? t('traffic.map.path.bridged', { n: res.skipped }) : '');
    if (res.direct) return t(res.direct === 'is' ? 'traffic.map.path.direct_is' : 'traffic.map.path.direct_rf');
    return t(res.used ? 'traffic.map.path.off_map' : 'traffic.map.path.none');
  }

  function drawPaths() {
    const rows = st.path ? [rowOf(st.path)].filter(Boolean) : st.auto ? autoRows(st.shown, st.now) : [];
    setData(st.map, PATHS, pathsOf(rows, byCall(st.rows), home(), place.callsign));
    if (st.path) st.status.path = pathStatus(st.path);
  }

  function drawCoverage() {
    if (!coverage.on()) { setData(st.map, COVERAGE, null); return; }
    const cov = coverageOf(st.shown, byCall(st.rows), coverage.off);
    setData(st.map, COVERAGE, cov.data);
    coverage.paint(cov.relays);
  }

  function drawTrack() {
    const row = st.track && rowOf(st.track);
    if (!row || !st.records) { setData(st.map, TRACK, null); return; }
    const tr = trackOf(st.records, row, st.minutes, st.now);
    setData(st.map, TRACK, tr.data);
    st.status.track = tr.n < 2 ? t('traffic.map.track.sparse') : t('traffic.map.track.points', { n: tr.n });
  }

  async function loadTrack(key) {
    st.records = null;
    st.status.track = t('traffic.map.track.loading');
    onStatus();
    try {
      const d = await (await fetch(`/api/traffic/records?id=${encodeURIComponent(key)}`, { cache: 'no-store' })).json();
      if (st.track !== key) return;
      st.records = d.records || [];
    } catch (_) {
      if (st.track === key) st.status.track = t('traffic.map.track.failed');
    }
    if (st.map) drawTrack();
    onStatus();
  }

  auto.addEventListener('click', () => {
    st.auto = !st.auto;
    store(AUTO_KEY, st.auto ? '1' : '0');
    paintAuto();
    if (st.auto && coverage.on()) coverage.close();            // its toggle redraws
    if (st.map) drawPaths();
  });
  setInterval(() => { if (st.map && trails.fading()) setData(st.map, TRAILS, trails.features(performance.now())); }, FADE_MS);

  return {
    ready(map) { st.map = map; },
    // rows: what the list shows; shown: what the map draws of it; minutes: the list's window (0: all).
    draw(rows, shown, now, minutes) {
      Object.assign(st, { rows, shown, now, minutes });
      if (!st.map) return;
      trails.update(shown.filter((r) => r.type === 'aircraft' && r.live),
        (a) => darken(altColor(a.on_ground ? 'ground' : a.alt_ft)), performance.now());
      setData(st.map, TRAILS, trails.features(performance.now()));
      drawPaths();
      drawCoverage();
      if (st.track) drawTrack();
    },
    // The Coverage card opened or closed, or a relay was turned off or on.
    coverageChanged() {
      if (coverage.on() && st.auto) { st.auto = false; paintAuto(); }       // not remembered: closing it does not bring it back
      if (st.map) { drawPaths(); drawCoverage(); }
    },
    // The popup's buttons: which are on, what each says.
    state: (key) => ({ track: st.track === key, path: st.path === key,
      trackStatus: st.track === key ? st.status.track : '', pathStatus: st.path === key ? st.status.path : '' }),
    togglePath(key) {
      st.path = st.path === key ? null : key;
      if (st.map) drawPaths();
      onStatus();
    },
    // A tracked station opened: its track, without a press (one track at a time).
    showTrack(key) {
      if (st.track === key) return;
      st.track = key;
      loadTrack(key);
    },
    toggleTrack(key) {
      st.track = st.track === key ? null : key;
      if (st.track) loadTrack(key); else { st.records = null; if (st.map) drawTrack(); onStatus(); }
    },
  };
}
