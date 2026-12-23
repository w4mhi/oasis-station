/*
 * The DOM half of the band-plan pages (index.html, band.html): the bar, the
 * callouts, the ticks, the tooltip and the lookup, once. What a row IS comes
 * from /js/band-plan.js (pure, tested); this only turns it into markup.
 * The plan is the SELECTED one (/api/band-plan): the page names whose it is
 * by the plan's own name. Words through OasisBandPlan.text (the page's t()).
 */
(function () {
  'use strict';
  var BP = window.OasisBandPlan;
  function T(key, vars) { return BP.text(key, vars || {}); }

  function eh(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  function ea(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/"/g, '&quot;');
  }
  function colorOf(kind) { return (BP.KINDS[kind] || { color: '#888' }).color; }

  /** The plan document. Always read the body, an error status's too: an unread
   *  fetch() body pins 2 MiB of /dev/shm on the kiosk's Chromium. */
  function loadPlan() {
    return fetch('/api/band-plan', { cache: 'no-store' }).then(function (r) {
      return r.text().then(function (text) {
        var body = null;
        try { body = JSON.parse(text); } catch (e) { body = null; }
        if (!r.ok || !body || !body.ok) {
          throw new Error((body && body.error) || ('HTTP ' + r.status));
        }
        return body;
      });
    });
  }

  function bandHead(b) {
    var m = String(b.id).match(/^(\d+(?:\.\d+)?)(cm|mm|m|km)$/i);
    return m ? { num: m[1], unit: m[2] } : { num: b.label, unit: '' };
  }

  function rangeText(lo, hi) { return BP.mhz(lo) + '–' + BP.mhz(hi); }

  function barRow(plan, b, row) {
    var span = row.hi - row.lo;
    var pct = function (hz) { return ((hz - row.lo) / span * 100).toFixed(3) + '%'; };
    var segs = row.segments.map(function (s) {
      var w = (s.hi - s.lo) / span * 100;
      var text = s.kind === 'none' ? '' : s.kind.replace(/-/g, ' ');
      return '<div class="bp-seg" style="width:' + w.toFixed(3) + '%;background:' + colorOf(s.kind) + '"'
        + ' data-band="' + ea(b.id) + '" data-lo="' + s.lo + '" data-hi="' + s.hi + '"'
        + ' data-label="' + ea(s.label) + '" data-detail="' + ea(s.detail) + '">'
        + (w > 7 && text ? '<span class="bp-seg-label">' + eh(text) + '</span>' : '')
        + '</div>';
    }).join('');
    var callouts = row.spots.map(function (s) {
      return '<div class="callout-marker type-' + ea(s.kind) + '" style="left:' + pct(s.lo) + '">'
        + '<div class="callout-line"></div><div class="callout-label">'
        + '<span class="callout-freq">' + eh(s.label) + '</span>'
        + (s.detail ? '<span class="callout-sub">' + eh(s.detail) + '</span>' : '')
        + '</div></div>';
    }).join('');
    var ticks = function (side) {
      return row.ticks.filter(function (t) { return t.side === side; }).map(function (t) {
        return '<div class="tick-marker" style="left:' + pct(t.hz) + '"><span class="tick-freq">'
          + eh(BP.mhz(t.hz)) + '</span></div>';
      }).join('');
    };
    return '<div class="callouts-above">' + ticks('above') + '</div>'
      + '<div class="bar">' + segs + '</div>'
      + '<div class="callouts-below">' + callouts + ticks('below') + '</div>';
  }

  /** One band as the legacy row: number, bars, and the notes column. */
  function bandRow(plan, b) {
    var head = bandHead(b);
    var badge = BP.licenseBadge(plan, b.id);
    var div = document.createElement('div');
    div.className = 'band-row';
    div.dataset.band = b.id;
    div.innerHTML =
      '<div class="band-lbl">'
      + '<span class="band-num">' + eh(head.num) + '</span>'
      + '<span class="band-unit">' + eh(head.unit) + '</span>'
      + '<span class="band-mhz">' + rangeText(b.lo, b.hi) + '&nbsp;MHz</span>'
      + '</div>'
      + '<div class="band-body">' + BP.rows(plan, b.id).map(function (row) {
        return barRow(plan, b, row);
      }).join('') + '</div>'
      + '<div class="band-notes">'
      + (badge ? '<span class="lic-badge">' + eh(badge) + '</span>' : '')
      + (b.status === 'secondary' ? '<span class="alloc-2nd">' + eh(T('bandplan.secondary')) + '</span>' : '')
      + (b.notes || []).map(function (n) { return '<span>' + eh(n) + '</span>'; }).join('')
      + '</div>';
    return div;
  }

  /** The kinds actually drawn for these bands, by label. */
  function legend(plan, bands) {
    var seen = {};
    bands.forEach(function (b) {
      BP.rows(plan, b.id).forEach(function (row) {
        row.segments.forEach(function (s) {
          seen[BP.kindName(s.kind)] = colorOf(s.kind);
        });
      });
    });
    return Object.keys(seen).sort().map(function (label) {
      return '<div class="legend-item"><div class="legend-swatch" style="background:' + seen[label]
        + '"></div><span>' + eh(label) + '</span></div>';
    }).join('');
  }

  function privilegeText(plan, bandId, lo, hi) {
    var parts = BP.privilegesIn(plan, bandId, lo, hi);
    if (!parts.length) return '';
    if (parts.length === 1 && parts[0].lo === lo && parts[0].hi === hi) {
      return eh(T('bandplan.license', { classes: parts[0].classes.join(', ') }));
    }
    return parts.map(function (p) {
      return rangeText(p.lo, p.hi) + ': ' + p.classes.join(', ');
    }).join('<br>');
  }

  /** Hover detail for every .bp-seg inside `container`, by delegation. */
  function attachTooltip(container, tip, plan) {
    function move(e) {
      tip.style.left = Math.min(e.clientX + 16, window.innerWidth - 290) + 'px';
      tip.style.top = Math.min(e.clientY + 14, window.innerHeight - 160) + 'px';
    }
    container.addEventListener('mouseover', function (e) {
      var seg = e.target.closest && e.target.closest('.bp-seg');
      if (!seg) return;
      var d = seg.dataset, lo = Number(d.lo), hi = Number(d.hi);
      var who = privilegeText(plan, d.band, lo, hi);
      tip.innerHTML = '<div class="tip-lbl">' + eh(d.label) + '</div>'
        + '<div class="tip-range">' + rangeText(lo, hi) + ' MHz</div>'
        + (d.detail ? '<div class="tip-detail">' + eh(d.detail) + '</div>' : '')
        + (who ? '<div class="tip-priv">' + who + '</div>' : '');
      tip.classList.add('on');
      move(e);
    });
    container.addEventListener('mousemove', function (e) {
      if (tip.classList.contains('on')) move(e);
    }, { passive: true });
    container.addEventListener('mouseout', function (e) {
      var seg = e.target.closest && e.target.closest('.bp-seg');
      if (seg && !(e.relatedTarget && seg.contains(e.relatedTarget))) tip.classList.remove('on');
    });
  }

  /** Hz from the lookup box, or NaN. */
  function inputHz(value, unit) {
    var v = parseFloat(value);
    if (isNaN(v)) return NaN;
    var scale = unit === 'kHz' ? 1e3 : unit === 'GHz' ? 1e9 : 1e6;
    return Math.round(v * scale);
  }

  /**
   * The lookup result as markup, and which band it landed in.
   * `onlyBand` limits a hit to one band (band.html); null searches every band.
   */
  function lookupResult(plan, hz, onlyBand) {
    var shown = BP.mhz(hz) + ' MHz';
    var res = BP.lookup(plan, hz);
    if (!res || (onlyBand && res.band.id !== onlyBand.id)) {
      var miss = onlyBand
        ? T('bandplan.lookup.outside', { freq: shown, band: onlyBand.title || onlyBand.label })
        : T('bandplan.lookup.none', { plan: plan.name, freq: shown });
      return { html: '<span class="sr-miss">' + eh(miss) + '</span>', band: null };
    }
    var who = res.classes.length ? '<span style="color:var(--text-dim)">' + eh(res.classes.join(', ')) + '</span>' : '';
    if (res.spot) {
      return { band: res.band.id, html: '<span class="sr-hit">✓ ' + eh(shown) + '</span>'
        + '<span style="color:var(--text-dim)">—</span><strong>' + eh(res.spot.detail || res.spot.label)
        + '</strong>' + who };
    }
    var s = res.segment;
    if (!s) return { html: '<span class="sr-miss">' + eh(T('bandplan.lookup.not_found', { band: res.band.label })) + '</span>', band: res.band.id };
    return { band: res.band.id, html: '<span class="sr-hit">✓ ' + eh(shown) + '</span>'
      + '<span class="sr-swatch" style="background:' + colorOf(s.kind) + '"></span>'
      + '<strong style="color:' + colorOf(s.kind) + '">' + eh(s.label) + '</strong>'
      + '<span style="color:var(--text-dim)">' + rangeText(s.lo, s.hi) + ' MHz</span>' + who };
  }

  /** The lookup box: the hit (and its band, to scroll to) on Find or Enter. */
  function wireLookup(plan, onlyBand, onHit) {
    var input = document.getElementById('fi'), unit = document.getElementById('fu');
    var sr = document.getElementById('sr');
    function run() {
      var hz = inputHz(input.value, unit.value);
      if (isNaN(hz)) { sr.className = 'sr-box'; return; }
      var res = lookupResult(plan, hz, onlyBand);
      sr.innerHTML = res.html;
      sr.className = 'sr-box on';
      if (onHit) onHit(res.band);
    }
    document.getElementById('find').addEventListener('click', run);
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') run(); });
  }

  /** A plan that could not be shown, said where the content would be. */
  function showError(host, message) {
    host.innerHTML = '<p class="bp-error">' + eh(message) + '</p>';
  }

  window.OasisBandPlanView = {
    eh: eh, loadPlan: loadPlan, bandRow: bandRow, legend: legend, attachTooltip: attachTooltip,
    inputHz: inputHz, lookupResult: lookupResult, rangeText: rangeText, wireLookup: wireLookup,
    showError: showError,
  };
})();
