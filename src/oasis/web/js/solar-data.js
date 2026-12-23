/*
 * solar-data.js — the HAMQSL report's storage contract, shared: parse and save
 * (the solar tool, WINLINK's APPLY), read (Gray Line, the grid calculator).
 * localStorage['solar-history'], newest first. ES module.
 */
var HISTORY_KEY = 'solar-history';
var MAX_HISTORY = 5;

// A report with every text in it HTML-escaped, deep: the pages write it into
// their markup, and a report can arrive as a Winlink attachment, so a crafted
// one must never run script on the station (P1, 2026-10-14). The values are
// numbers and short words (153, QUIET, Good), which escaping leaves alone.
var ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function escaped(value) {
  if (typeof value === 'string') return value.replace(/[&<>"']/g, function (c) { return ESCAPES[c]; });
  if (Array.isArray(value)) return value.map(escaped);
  if (value && typeof value === 'object') {
    var out = {};
    Object.keys(value).forEach(function (k) { out[k] = escaped(value[k]); });
    return out;
  }
  return value;
}

// The newest saved report, escaped (above), or null. `storage` defaults to
// localStorage in the browser; tests pass a stub exposing getItem().
function latestSolar(storage) {
  var s = storage || (typeof localStorage !== 'undefined' ? localStorage : null);
  if (!s) return null;
  try {
    var hist = JSON.parse(s.getItem(HISTORY_KEY) || 'null');
    return (Array.isArray(hist) && hist.length) ? escaped(hist[0]) : null;
  } catch (e) {
    return null;
  }
}

// {day, night} conditions for a band group (e.g. '30m-20m'), or {} if absent.
function bandCondition(report, group) {
  if (!report || !report.bands) return {};
  return report.bands[group] || {};
}

// Hours since the report was saved (report.savedAt is an ISO string written by
// solar.js). Infinity when unknown, so callers treat it as "stale".
function ageHours(report, nowMs) {
  if (!report || !report.savedAt) return Infinity;
  var saved = new Date(report.savedAt).getTime();
  if (isNaN(saved)) return Infinity;
  var now = (typeof nowMs === 'number') ? nowMs : Date.now();
  return (now - saved) / 3600000;
}

function isStale(report, hours, nowMs) {
  return ageHours(report, nowMs) > (typeof hours === 'number' ? hours : 24);
}

// Distance (km) -> ordered band groups likely usable for that path (best first).
// Coarse by necessity — matched to HAMQSL's grouped bands. Refine with operator
// feedback; the groups map to solar.js's BAND_ORDER.
function bandsForDistanceKm(km) {
  if (km == null || isNaN(km)) return [];
  if (km < 400) return ['80m-40m'];                       // NVIS / very short
  if (km < 1500) return ['80m-40m', '30m-20m'];           // short
  if (km < 3500) return ['30m-20m', '17m-15m'];           // medium
  if (km < 7000) return ['30m-20m', '17m-15m', '12m-10m']; // long
  return ['17m-15m', '12m-10m', '30m-20m'];               // very long
}

// HAMQSL's XML as the report the pages keep; throws Error('invalid_xml').
function parseHAMQSL(xmlStr, Parser) {
  var doc = new (Parser || DOMParser)().parseFromString(xmlStr, 'application/xml');
  if (doc.querySelector('parsererror') || !doc.querySelector('solardata')) throw new Error('invalid_xml');
  function txt(tag) {
    var el = doc.querySelector(tag);
    return el ? el.textContent.trim() : '';
  }
  var bands = {};
  doc.querySelectorAll('calculatedconditions band').forEach(function (el) {
    var name = el.getAttribute('name');
    if (!bands[name]) bands[name] = {};
    bands[name][el.getAttribute('time')] = el.textContent.trim();
  });
  var vhf = [];
  doc.querySelectorAll('calculatedvhfconditions phenomenon').forEach(function (el) {
    vhf.push({ name: el.getAttribute('name'), location: el.getAttribute('location'), value: el.textContent.trim() });
  });
  var out = { bands: bands, vhf: vhf, savedAt: new Date().toISOString() };
  ['source', 'updated', 'solarflux', 'aindex', 'kindex', 'xray', 'sunspots', 'solarwind', 'magneticfield',
    'geomagfield', 'signalnoise', 'protonflux', 'aurora'].forEach(function (k) { out[k] = txt(k); });
  return out;
}

// Keep a report first in the history (the same bulletin again only refreshes it); the history.
function saveReport(data, storage) {
  var s = storage || localStorage;
  var hist = [];
  try { hist = JSON.parse(s.getItem(HISTORY_KEY) || '[]') || []; } catch (e) { hist = []; }
  if (!hist.length || hist[0].updated !== data.updated) hist.unshift(data);
  else hist[0] = data;
  hist = hist.slice(0, MAX_HISTORY);
  s.setItem(HISTORY_KEY, JSON.stringify(hist));
  return hist;
}

export { HISTORY_KEY, escaped, latestSolar, bandCondition, ageHours, isStale, bandsForDistanceKm, parseHAMQSL, saveReport };
