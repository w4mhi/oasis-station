/*
 * web/js/band-plan.js — everything a page derives from a band plan.
 *
 * THE PLAN FILE CARRIES ENTRIES, NOT LAYOUT: a flat list of bands, sub-band
 * uses, spots, privileges and emissions in Hz (common/band_plan.py owns the
 * format). Rows, which side a label sits on, the
 * ticks, the licence badge and what fills the stretch between two FCC ranges
 * are all worked out HERE, once, so the Band Plan index, the one-band page and
 * the all-bands page cannot disagree -- and RADIO's band strip reads the same
 * answers through strip() and describe().
 *
 * PURE: no DOM, no fetch. The pages do both; node's test runner can load this.
 * Its own words are text keys (the language files), turned into text by
 * OasisBandPlan.text, which a page sets to its translation function.
 *
 * FREQUENCIES STAY INTEGER Hz until they become text. mhz() formats by string
 * surgery rather than by dividing, because 146.52 as a float division is
 * 146.51999999999998 and a tick that reads like that is a tick nobody trusts.
 */
(function (root, factory) {
  var api = factory();
  root.OasisBandPlan = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* The colour and name (a text key) of each use kind: common/band_plan.py's
     closed list, plus `none`, the filler drawn where a band has no sub-band. */
  var KINDS = {
    'cw':          { color: '#e63946', key: 'bandplan.kind.cw' },
    'ssb':         { color: '#4895ef', key: 'bandplan.kind.ssb' },
    'am':          { color: '#ff9f1c', key: 'bandplan.kind.am' },
    'digital':     { color: '#f4a261', key: 'bandplan.kind.digital' },
    'beacon':      { color: '#2ec4b6', key: 'bandplan.kind.beacon' },
    'fm-simplex':  { color: '#c77dff', key: 'bandplan.kind.fm-simplex' },
    'fm-repeater': { color: '#7b2d8b', key: 'bandplan.kind.fm-repeater' },
    'atv':         { color: '#ffd60a', key: 'bandplan.kind.atv' },
    'satellite':   { color: '#06d6a0', key: 'bandplan.kind.satellite' },
    'mixed':       { color: '#a8b5c8', key: 'bandplan.kind.mixed' },
    'none':        { color: '#1e2a38', key: 'bandplan.kind.none' }
  };

  // A page sets this to its translation function; the bare key otherwise.
  var api = { text: function (key) { return key; } };
  function T(key, vars) { return api.text(key, vars || {}); }

  /** "146.52" from 146520000. String surgery, never division -- see the header. */
  function mhz(hz) {
    var s = String(Math.round(Number(hz)));
    if (s.length < 7) s = new Array(8 - s.length).join('0') + s;
    var whole = s.slice(0, -6);
    var frac = s.slice(-6).replace(/0+$/, '');
    return frac ? whole + '.' + frac : whole;
  }

  function entries(plan, layer, bandId) {
    return ((plan && plan.entries) || []).filter(function (e) {
      return e.layer === layer && (bandId === undefined || e.band === bandId);
    });
  }

  function band(plan, id) {
    var found = null;
    entries(plan, 'band').forEach(function (e) { if (e.id === id) found = e; });
    return found;
  }

  /** Amateur bands, highest frequency first -- the order the index has always used. */
  function amateurBands(plan) {
    return entries(plan, 'band').filter(function (e) { return e.kind === 'amateur'; })
      .sort(function (a, b) { return b.lo - a.lo; });
  }

  /* HF BELOW 30 MHz, INCLUDING 160 m. The ITU calls 1.8 MHz MF; every amateur
     calls 160 m an HF band, and this is an amateur page. The legacy index filed
     1.25 m (222 MHz) under UHF and 33 and 23 cm under "Microwave"; by frequency
     they are VHF and UHF, and a grouping that is derived cannot drift. */
  function group(hz) {
    if (hz < 1.8e6) return 'LF/MF';                     // 2200 m and 630 m
    if (hz < 30e6) return 'HF';
    if (hz < 300e6) return 'VHF';
    if (hz < 3000e6) return 'UHF';
    if (hz < 30e9) return 'SHF';
    return 'EHF';
  }

  function classOrder(plan) {
    return ((plan && plan.license_classes) || []);
  }

  function classLabels(plan, ids) {
    var want = {};
    ids.forEach(function (id) { want[id] = true; });
    return classOrder(plan).filter(function (c) { return want[c.id]; })
      .map(function (c) { return c.label; });
  }

  /** The lowest class held, as a badge: "Tech+", "General+", "Extra"; null for none. */
  function badgeOf(plan, held) {
    var order = classOrder(plan);
    for (var i = 0; i < order.length; i++) {
      if (held[order[i].id]) {
        var name = order[i].short || order[i].label;
        return i === order.length - 1 ? name : name + '+';
      }
    }
    return null;
  }

  /** A band's badge (any privilege in it), or null for a plan with no privilege layer. */
  function licenseBadge(plan, bandId) {
    var held = {};
    entries(plan, 'privilege', bandId).forEach(function (p) {
      (p.classes || []).forEach(function (c) { held[c] = true; });
    });
    return badgeOf(plan, held);
  }

  /** Privilege stretches overlapping lo..hi, clipped to it, with class LABELS. */
  function privilegesIn(plan, bandId, lo, hi) {
    return entries(plan, 'privilege', bandId)
      .filter(function (p) { return p.lo < hi && p.hi > lo; })
      .sort(function (a, b) { return a.lo - b.lo; })
      .map(function (p) {
        return { lo: Math.max(p.lo, lo), hi: Math.min(p.hi, hi),
                 classes: classLabels(plan, p.classes || []) };
      });
  }

  function gapPieces(privs, x, y) {
    // A plan with no privilege layer (most countries' hand-written plans) says
    // nothing about who may transmit, so a gap there is only "no sub-band".
    var points = [x, y];
    privs.forEach(function (p) {
      if (p.lo > x && p.lo < y) points.push(p.lo);
      if (p.hi > x && p.hi < y) points.push(p.hi);
    });
    points = points.filter(function (v, i, a) { return a.indexOf(v) === i; })
      .sort(function (a, b) { return a - b; });
    var out = [];
    for (var i = 0; i + 1 < points.length; i++) {
      var lo = points[i], hi = points[i + 1];
      var allowed = !privs.length || privs.some(function (p) { return p.lo <= lo && hi <= p.hi; });
      var label = T(allowed ? 'bandplan.gap.unplanned' : 'bandplan.gap.not_allocated');
      var last = out[out.length - 1];
      if (last && last.label === label && last.hi === lo) { last.hi = hi; continue; }
      out.push({ lo: lo, hi: hi, kind: 'none', label: label,
                 detail: T(allowed ? 'bandplan.gap.unplanned.detail' : 'bandplan.gap.not_allocated.detail') });
    }
    return out;
  }

  /**
   * The rows band.html draws for one band.
   *
   * Every legacy row began with its first label BELOW the bar and alternated,
   * and every callout sat below; both are derived now instead of stored. Ticks
   * are the segment boundaries plus the band's extra_ticks, placed on the side
   * the legacy page's own rule put them.
   */
  function rows(plan, bandId) {
    var b = band(plan, bandId);
    if (!b) return [];
    var edges = [b.lo].concat(b.row_breaks || [], [b.hi]);
    var uses = entries(plan, 'use', bandId).sort(function (x, y) { return x.lo - y.lo; });
    var privs = entries(plan, 'privilege', bandId);
    var spots = entries(plan, 'spot', bandId);
    var out = [];
    for (var r = 0; r + 1 < edges.length; r++) {
      var a = edges[r], z = edges[r + 1], lastRow = r + 2 === edges.length;
      var segs = [], cursor = a;
      uses.forEach(function (u) {
        if (!(u.lo < z && u.hi > a)) return;
        var lo = Math.max(u.lo, a), hi = Math.min(u.hi, z);
        if (lo > cursor) segs = segs.concat(gapPieces(privs, cursor, lo));
        segs.push({ lo: lo, hi: hi, kind: u.kind, label: u.label, detail: u.detail || '' });
        cursor = Math.max(cursor, hi);
      });
      if (cursor < z) segs = segs.concat(gapPieces(privs, cursor, z));
      segs.forEach(function (s, i) { s.side = i % 2 === 0 ? 'below' : 'above'; });

      var sideAt = {};
      segs.forEach(function (s) { sideAt[s.lo] = s.side; });
      if (segs.length) {
        sideAt[segs[segs.length - 1].hi] = segs[segs.length - 1].side === 'below' ? 'above' : 'below';
      }
      var marks = {};
      segs.forEach(function (s) { marks[s.lo] = true; marks[s.hi] = true; });
      (b.extra_ticks || []).forEach(function (t) { if (t > a && t < z) marks[t] = true; });
      var ticks = Object.keys(marks).map(Number).sort(function (x, y) { return x - y; })
        .map(function (hz, i) {
          return { hz: hz, side: sideAt[hz] || (i % 2 === 0 ? 'above' : 'below') };
        });

      out.push({
        lo: a, hi: z, segments: segs, ticks: ticks,
        spots: spots.filter(function (s) { return s.lo >= a && (s.lo < z || (lastRow && s.lo === z)); }),
      });
    }
    return out;
  }

  /* A SPOT MATCHES WITHIN 11 kHz, the legacy pages' own tolerance (0.011 MHz):
     close enough that 146.52 finds the calling frequency, far enough apart that
     neighbouring 20 kHz channels do not. */
  var SPOT_TOLERANCE_HZ = 11000;

  /** The spot nearest hz within the tolerance (in one band, or any), or null. */
  function nearestSpot(plan, hz, bandId) {
    var spot = null, best = Infinity;
    entries(plan, 'spot', bandId).forEach(function (s) {
      var d = Math.abs(s.lo - hz);
      if (d <= SPOT_TOLERANCE_HZ && d < best) { spot = s; best = d; }
    });
    return spot;
  }

  function covers(e, hz, b) {
    return e.lo <= hz && (hz < e.hi || (hz === e.hi && e.hi === b.hi));
  }

  /** What is at `hz`: the amateur band, a nearby spot, the segment, who may transmit, which modes. */
  function lookup(plan, hz) {
    var b = null;
    amateurBands(plan).forEach(function (e) { if (e.lo <= hz && hz <= e.hi) b = e; });
    if (!b) return null;
    var spot = nearestSpot(plan, hz, b.id);
    var segment = null;
    rows(plan, b.id).forEach(function (row) {
      row.segments.forEach(function (s) {
        if (!segment && covers(s, hz, b)) segment = s;
      });
    });
    var classIds = [], modes = [];
    entries(plan, 'privilege', b.id).forEach(function (p) {
      if (covers(p, hz, b)) (p.classes || []).forEach(function (c) { if (classIds.indexOf(c) < 0) classIds.push(c); });
    });
    entries(plan, 'emission', b.id).forEach(function (e) {
      if (covers(e, hz, b)) (e.modes || []).forEach(function (m) { if (modes.indexOf(m) < 0) modes.push(m); });
    });
    return { band: b, spot: spot, segment: segment,
             classes: classLabels(plan, classIds), modes: modes };
  }

  /* ── RADIO ────────────────────────────────────────────────────────────
     RADIO shows EVERY band -- the services as well as amateur radio -- because
     most of what an RTL-SDR tunes is not ham radio. The Band Plan page never
     calls these; its amateurBands() stays amateur-only. */

  /** Everything inside lo..hi, clipped to it, sorted by frequency. */
  function strip(plan, lo, hi) {
    if (!plan) return { bands: [], uses: [], spots: [] };
    var inside = function (e) { return e.lo < hi && e.hi > lo; };
    var byLo = function (x, y) { return x.lo - y.lo; };
    return {
      bands: entries(plan, 'band').filter(inside).map(function (b) {
        return { id: b.id, kind: b.kind, label: b.label, amateur: b.kind === 'amateur',
                 lo: Math.max(b.lo, lo), hi: Math.min(b.hi, hi) };
      }).sort(byLo),
      uses: entries(plan, 'use').filter(inside).map(function (u) {
        return { band: u.band, kind: u.kind, label: u.label,
                 lo: Math.max(u.lo, lo), hi: Math.min(u.hi, hi) };
      }).sort(byLo),
      // A spot exactly ON an edge is inside: WX1 at 162.550 is the band's own top.
      spots: entries(plan, 'spot').filter(function (sp) { return sp.lo >= lo && sp.lo <= hi; })
        .map(function (sp) {
          return { hz: sp.lo, label: sp.label, kind: sp.kind, band: sp.band || null };
        }).sort(function (x, y) { return x.hz - y.hz; }),
    };
  }

  /** The badge AT hz: the classes allowed there. */
  function badgeAt(plan, b, hz) {
    var held = {};
    entries(plan, 'privilege', b.id).forEach(function (p) {
      if (covers(p, hz, b)) (p.classes || []).forEach(function (c) { held[c] = true; });
    });
    return badgeOf(plan, held);
  }

  /**
   * RADIO's one line about the tuned frequency, or null between allocations.
   *
   * THE LINE IS THE ONLY CARRIER, not a tooltip. The kiosk renders no `title`
   * and has no hover, so what the strip cannot fit in a label -- and on a 1.2 MHz
   * window that is most of them -- has to be said here, where it follows the
   * dial. Amateur first ("2 m · FM Repeater · Tech+"), then any service that
   * shares the spot ("ISM 915"), then a channel or calling frequency within the
   * spot tolerance -- by name, or by what it is for when its name is a number.
   */
  function describe(plan, hz) {
    if (!plan) return null;
    var parts = [];
    var here = entries(plan, 'band').filter(function (b) { return b.lo <= hz && hz <= b.hi; })
      .sort(function (x, y) {
        return (x.kind === 'amateur' ? 0 : 1) - (y.kind === 'amateur' ? 0 : 1)
          || (x.hi - x.lo) - (y.hi - y.lo);
      });
    here.forEach(function (b) {
      if (b.kind !== 'amateur') { parts.push(b.label); return; }
      var line = [b.label];
      var hit = lookup(plan, hz);
      if (hit && hit.band.id === b.id && hit.segment) line.push(hit.segment.label);
      var badge = badgeAt(plan, b, hz);
      if (badge) line.push(badge);
      parts.push(line.join(' \u00b7 '));
    });
    var spot = nearestSpot(plan, hz);
    if (spot) {
      // A LABEL THAT IS ONLY A FREQUENCY ("146.52", "121.500") repeats the dial
      // it sits under, so say what the spot is FOR instead. A label that is a
      // name ("Ch 16", "WX1", "AIS 1") is what an operator calls it, and stays.
      var text = /^[0-9.]+$/.test(String(spot.label)) ? (spot.detail || spot.label) : spot.label;
      if (parts.indexOf(text) < 0) parts.push(text);
    }
    return parts.length ? parts.join(' \u00b7 ') : null;
  }

  api.KINDS = KINDS;
  api.kindName = function (kind) { return KINDS[kind] ? T(KINDS[kind].key) : kind; };
  [mhz, entries, band, amateurBands, group, licenseBadge, privilegesIn, rows, lookup, strip, describe]
    .forEach(function (fn) { api[fn.name] = fn; });
  api.SPOT_TOLERANCE_HZ = SPOT_TOLERANCE_HZ;
  return api;
});
