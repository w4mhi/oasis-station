// The satellites map: Natural Earth's countries (/api/satellites/world) on an
// equirectangular world, either the whole width with its latitudes cut to fit
// round the station, or zoomed round the station (geo.js fitView), a 30 degree grid, the station's house (the traffic
// map's), and what moves: each satellite the roster keeps, as old oasis's bird
// in its kind's colour, a footprint for those up (filled when monitored, dotted
// otherwise), every monitored one's track dimmer, the chosen one's coverage washed in and its
// track bright (one orbit back dotted, the next solid). Lines and areas are drawn at -360, 0 and +360 so whatever crosses the
// date line comes in from the other side; land and grid too, and a bird is
// drawn in the copy nearest the middle of the view. Glyphs and names keep their size in
// pixels whatever the map's scale.

import * as G from './geo.js';
import { BOX, PATH as BIRD } from './bird.js';
import { placeLabels } from './labels.js';

const NS = 'http://www.w3.org/2000/svg';
const COPIES = [-360, 0, 360];
const GRID_DEG = 30;
const BIRD_PX = { small: 22, big: 33 };       // a bird; a monitored, up or chosen one (the maintainer: 50% bigger)
const HIT_PX = 14;                            // the click target's radius round a small bird
const LABEL_PX = 11;
const HOUSE_PATH = 'M-8.5 -1.2 L-8.5 -11.5 L0 -19.5 L8.5 -11.5 L8.5 -1.2 Z';     // the traffic map's
const HOUSE_PX = 22;                                                             // its height on screen

function el(name, attrs = {}, parent = null) {
  const node = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}

function copies(parent, cls, points, close = false) {
  for (const dx of COPIES) el('path', { class: cls, d: G.path(points, dx, close) }, parent);
}

export function createWorld(svg, { onPick }) {
  const g = (id) => svg.querySelector(`#${id}`);
  const land = g('sm-land'), grid = g('sm-grid'), wash = g('sm-wash'), foot = g('sm-foot');
  const mtracks = g('sm-mtracks'), tracks = g('sm-tracks'), home = g('sm-home'), sats = g('sm-sats');
  const markers = new Map();          // norad -> {g, hit, glyph, label, big, at, named, rank}
  let places = {};                    // norad -> where its name went last time ('above'...: labels.js)
  let unit = 1;                       // screen pixels per degree
  let centerLat = 0, centerLon = 0, cx = 180;
  let span = G.W;                     // degrees of longitude shown
  let place = null;

  fetch('/api/satellites/world').then((r) => r.json()).then((doc) => {
    const d = doc.polys.map((ring) => ring.map(([lon, lat], i) => `${i ? 'L' : 'M'}${G.x(lon).toFixed(2)} ${G.y(lat).toFixed(2)}`).join('') + 'Z').join('');
    el('path', { class: 'sm-country', d, id: 'sm-land-0' }, land);
    for (const dx of [-360, 360]) el('use', { href: '#sm-land-0', transform: `translate(${dx} 0)` }, land);
  }).catch(() => { /* the satellites still show over the sea */ });

  for (let lon = -540; lon < 540; lon += GRID_DEG) el('line', { class: 'sm-grid', x1: G.x(lon), y1: 0, x2: G.x(lon), y2: G.H }, grid);
  for (let lat = -90 + GRID_DEG; lat < 90; lat += GRID_DEG) el('line', { class: lat ? 'sm-grid' : 'sm-grid sm-equator', x1: -G.W, y1: G.y(lat), x2: 2 * G.W, y2: G.y(lat) }, grid);

  const px = (n) => n / unit;         // pixels in map units

  function placeMarker(m, s) {
    const size = m.big ? BIRD_PX.big : BIRD_PX.small;
    const k = px(size) / BOX;
    const sx = G.nearX(s.lon, cx);
    m.hit.setAttribute('cx', sx.toFixed(3));
    m.hit.setAttribute('cy', G.y(s.lat).toFixed(3));
    m.hit.setAttribute('r', px(Math.max(HIT_PX, size / 2)).toFixed(3));
    m.glyph.setAttribute('transform', `translate(${sx.toFixed(3)} ${G.y(s.lat).toFixed(3)}) scale(${k.toFixed(5)}) translate(${-BOX / 2} ${-BOX / 2})`);
    m.label.setAttribute('font-size', px(LABEL_PX).toFixed(3));
  }

  /** Every name shown, staggered round its bird so none covers another (labels.js),
   *  the chosen first, then the monitored, then the highest up. */
  function layoutNames() {
    const all = [...markers.values()].filter((m) => m.at);
    const birds = all.map((m) => ({ x: G.nearX(m.at.lon, cx) * unit, y: G.y(m.at.lat) * unit, size: m.big ? BIRD_PX.big : BIRD_PX.small }));
    const named = all.filter((m) => m.named).sort((a, b) => a.rank - b.rank || b.at.el - a.at.el);
    const items = named.map((m) => ({ id: m.at.norad, x: G.nearX(m.at.lon, cx) * unit, y: G.y(m.at.lat) * unit,
      size: m.big ? BIRD_PX.big : BIRD_PX.small, text: m.at.name }));
    const laid = placeLabels(items, birds, LABEL_PX, places);
    places = Object.fromEntries(Object.entries(laid).map(([id, p]) => [id, p.place]));
    for (const m of named) {
      const p = laid[m.at.norad];
      m.label.setAttribute('x', (p.x / unit).toFixed(3));
      m.label.setAttribute('y', (p.y / unit).toFixed(3));
      m.label.setAttribute('text-anchor', p.anchor);
    }
  }

  function drawHome() {
    home.replaceChildren();
    if (!place) return;
    const k = px(HOUSE_PX) / 20;
    const t = `translate(${G.nearX(place.lon, cx).toFixed(3)} ${G.y(place.lat).toFixed(3)}) scale(${k.toFixed(5)})`;
    el('path', { class: 'sm-home-halo', d: HOUSE_PATH, transform: t }, home);
    el('path', { class: 'sm-home', d: HOUSE_PATH, transform: t }, home);
  }

  /** Fit the view to the box, and every glyph to the new scale. */
  function fit() {
    const r = svg.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const [x0, y0, w, h] = G.fitView(r.width / r.height, centerLat, centerLon, place ? span : G.W);
    svg.setAttribute('viewBox', `${x0.toFixed(2)} ${y0.toFixed(2)} ${w} ${h.toFixed(2)}`);
    cx = x0 + w / 2;
    unit = Math.min(r.width / w, r.height / h);
    drawHome();
    for (const m of markers.values()) if (m.at) placeMarker(m, m.at);
    layoutNames();
  }
  new ResizeObserver(fit).observe(svg);

  function setHome(lat, lon) {
    place = lat == null || lon == null ? null : { lat, lon };
    centerLat = place ? place.lat : 0;
    centerLon = place ? place.lon : 0;
    fit();
  }

  /** Degrees of longitude to show round the station (360: the world). */
  function setSpan(deg) {
    span = deg;
    fit();
  }

  /** The satellites to show, where they are now: [{norad, name, lat, lon, alt, el, kind, mon}]. */
  function setSats(list, chosen) {
    const keep = new Set(list.map((s) => s.norad));
    for (const [norad, m] of markers) {
      if (!keep.has(norad)) { m.g.remove(); markers.delete(norad); }
    }
    for (const s of list) {
      let m = markers.get(s.norad);
      if (!m) {
        const grp = el('g', { class: 'sm-sat', tabindex: '0', role: 'button' }, sats);
        // An invisible disc under the bird: the bird's own shape is too thin to hit.
        m = { g: grp, hit: el('circle', { class: 'sm-hit' }, grp), glyph: el('path', { d: BIRD }, grp), label: el('text', {}, grp) };
        grp.addEventListener('click', () => onPick(s.norad));
        grp.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') onPick(s.norad); });
        markers.set(s.norad, m);
      }
      const isChosen = s.norad === chosen;
      m.big = s.mon || isChosen || s.el > 0;
      m.named = m.big;
      m.rank = isChosen ? 0 : s.mon ? 1 : 2;
      m.at = s;
      m.g.setAttribute('class', `sm-sat k-${s.kind}${s.mon ? ' mon' : ''}${s.el > 0 ? ' up' : ''}${isChosen ? ' chosen' : ''}`);
      placeMarker(m, s);
      if (m.label.textContent !== s.name) m.label.textContent = s.name;
      if (isChosen) sats.appendChild(m.g);          // on top
    }
    layoutNames();
  }

  /** Footprints of the satellites up ([{lat, lon, alt, kind, mon}]). A monitored
   *  one: the ground that sees it above the operator's floor filled (where it
   *  can be worked), the horizon a thin line round it. Any other: the horizon
   *  dotted, nothing filled. The chosen one filled strongest. */
  function setFootprints(list, chosen, minEl) {
    foot.replaceChildren();
    wash.replaceChildren();
    const covered = (s, cls) => {
      copies(wash, `sm-wash ${cls} k-${s.kind}`, G.footprintArea(s.lat, s.lon, s.alt, minEl), true);
      copies(foot, `sm-foot sm-horizon k-${s.kind}`, G.footprintRing(s.lat, s.lon, s.alt));
    };
    for (const s of list) {
      if (s.mon) covered(s, '');
      else copies(foot, `sm-foot sm-dot k-${s.kind}`, G.footprintRing(s.lat, s.lon, s.alt));
    }
    if (chosen) covered(chosen, 'sm-chosen');
  }

  /** The chosen satellite's track ({past, next} of [lat, lon]) in its kind's colour, or none. */
  function setTrack(tr, kind) {
    tracks.replaceChildren();
    if (!tr) return;
    copies(tracks, `sm-track sm-past k-${kind}`, G.unwrap(tr.past));
    copies(tracks, `sm-track sm-next k-${kind}`, G.unwrap(tr.next));
  }

  /** The monitored satellites' tracks ([{tr, kind}]), under the chosen one's. */
  function setTracks(list) {
    mtracks.replaceChildren();
    for (const { tr, kind } of list) {
      copies(mtracks, `sm-track sm-mon sm-past k-${kind}`, G.unwrap(tr.past));
      copies(mtracks, `sm-track sm-mon sm-next k-${kind}`, G.unwrap(tr.next));
    }
  }

  return { setHome, setSpan, setSats, setFootprints, setTrack, setTracks };
}
