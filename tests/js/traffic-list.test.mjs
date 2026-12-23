// TRAFFIC's list as old oasis drew it: the symbol's sprite cell and kind, the
// last-heard date, the age's band, the compass, the column filters.
import test from 'node:test';
import assert from 'node:assert';

const M = await import('../../src/oasis/plugins/traffic/web/list/list-model.js');

test('a hazard\'s comment gives up its size and containment, and keeps the rest in order', () => {
  assert.deepEqual(M.hazardFacts('RIVER Fire | Cause: Undetermined | Size: 0.1 Acres | Containment: 0%'),
    { facts: '0.1 Acres · 0%', rest: 'RIVER Fire | Cause: Undetermined' });       // the values, without their labels
  assert.deepEqual(M.hazardFacts('containment: 40% | Bridge out'), { facts: '40%', rest: 'Bridge out' });
  assert.deepEqual(M.hazardFacts('Road closed at the river'), { facts: '', rest: 'Road closed at the river' });
  assert.deepEqual(M.hazardFacts(null), { facts: '', rest: '' });
});

test('a symbol picks its sheet and cell, and an overlay character; a broken one falls back to home', () => {
  assert.deepEqual(M.symbolCell('/>'), { sheet: 0, col: 13, row: 1, overlay: '' });     // '>' is 62: cell 29
  assert.deepEqual(M.symbolCell('\\>'), { sheet: 1, col: 13, row: 1, overlay: '' });    // the alternate table
  assert.deepEqual(M.symbolCell('S#'), { sheet: 1, col: 2, row: 0, overlay: 'S' });     // an overlay over the alternate symbol
  assert.equal(M.symbolCell('1#').overlay, '1');
  assert.equal(M.symbolCell('a#').overlay, '');                                          // not an overlay character
  assert.deepEqual(M.symbolCell('/-'), M.symbolCell(null));
  assert.deepEqual(M.symbolCell('\u0000\u0000'), { sheet: 1, col: 0, row: 0, overlay: '' });
  assert.deepEqual(M.symbolCell(M.AIRCRAFT_SYMBOL), { sheet: 0, col: 6, row: 0, overlay: '' });
});

test('an aircraft\'s comment: squawk, an emergency flagged, military', () => {
  assert.deepEqual(M.aircraftComment({ squawk: '1200' }), [['traffic.ac.squawk', { code: '1200' }]]);
  assert.deepEqual(M.aircraftComment({ squawk: '7700', military: 'confirmed' }).map((b) => b[0]),
    ['traffic.ac.squawk', 'traffic.ac.emergency', 'traffic.ac.military']);
  assert.deepEqual(M.aircraftComment({ military: 'suspected' }), [['traffic.ac.suspected', {}]]);
  assert.deepEqual(M.aircraftComment({}), []);
  assert.equal(M.symbolKind('/X'), 'heli');
  assert.equal(M.symbolKind('\\^'), 'aircraft');
});

test('the kind is the code\'s, whatever the table; public safety needs the table too', () => {
  assert.equal(M.symbolKind('/>'), 'car');
  assert.equal(M.symbolKind('/k'), 'truck');
  assert.equal(M.symbolKind('/#'), 'digi');
  assert.equal(M.symbolKind('S#'), 'digi');
  assert.equal(M.symbolKind('/_'), 'wx');
  assert.equal(M.symbolKind('/Z'), 'other');
  assert.equal(M.symbolKind(null), 'other');
  // The primary table's safety codes: fire department, EOC, police, ambulance.
  ['/d', '/o', '/P', '/!', '/a', '/f', '/h', '/+', '/A', '/c'].forEach((s) => assert.equal(M.symbolKind(s), 'safety', s));
  // The alternate table: emergency, civil defence, and the badge as ARES, RACES, SATERN or bare.
  ['\\!', '\\c', '\\a', 'Aa', 'Ra', 'Sa'].forEach((s) => assert.equal(M.symbolKind(s), 'safety', s));
  // Not safety there: LoRa and Winlink badges, a church, a ham store, parking, a circle, a DX spot, a funnel cloud.
  ['La', 'Wa', '\\+', '\\h', '\\P', '\\o', '\\d', '\\f', '\\A'].forEach((s) => assert.equal(M.symbolKind(s), 'other', s));
});

test('last heard is the UTC date and time, then the local time', () => {
  const h = M.heardText(Date.UTC(2026, 9, 6, 22, 49, 28) / 1000);
  assert.equal(h.utc, '2026-10-06 22:49:28Z');
  assert.match(h.local, /^\d\d:49:28$/);
  assert.equal(M.heardText(NaN), null);
});

test('the age reads in s, m or h, green under 30 min, amber under 6 h', () => {
  assert.deepEqual(M.ageOf(12), { n: 12, unit: 's', band: 'ok' });
  assert.deepEqual(M.ageOf(29 * 60), { n: 29, unit: 'm', band: 'ok' });
  assert.deepEqual(M.ageOf(31 * 60), { n: 31, unit: 'm', band: 'warn' });
  assert.deepEqual(M.ageOf(5 * 3600), { n: 5, unit: 'h', band: 'warn' });
  assert.deepEqual(M.ageOf(7 * 3600), { n: 7, unit: 'h', band: 'old' });
  assert.equal(M.ageOf(-5).n, 0);
});

test('the compass and the bearing', () => {
  assert.equal(M.compass(0), 'n');
  assert.equal(M.compass(44), 'ne');
  assert.equal(M.compass(359), 'n');
  assert.equal(M.compass(-90), 'w');
  assert.ok(Math.abs(M.bearing(47, -122, 48, -122) - 0) < 0.01);
  assert.ok(Math.abs(M.bearing(47, -122, 47, -121) - 89.6) < 0.5);
});

test('the callsign filter is a prefix, or a wildcard over the whole call', () => {
  assert.ok(M.callMatches('K7ABC-9', 'k7'));
  assert.ok(!M.callMatches('WK7ABC', 'K7'));
  assert.ok(M.callMatches('K7ABC-9', 'K7*9'));
  assert.ok(!M.callMatches('K7ABC-10', 'K7*9'));
  assert.ok(M.callMatches('N0CALL', ''));
  assert.ok(M.callMatches('A.B', 'A.*'));                   // regex characters are literal
  assert.ok(!M.callMatches('AXB', 'A.*'));
});

test('the filters combine; no fix is its own grid choice', () => {
  const row = { call: 'K7ABC', kind: 'car', grid4: 'FN31' };
  const none = { call: 'K7XYZ', kind: 'car', grid4: '' };
  assert.ok(M.passes(row, { call: '', kind: '', grid: '' }));
  assert.ok(M.passes(row, { call: 'K7', kind: 'car', grid: 'FN31' }));
  assert.ok(!M.passes(row, { call: 'K7', kind: 'truck', grid: '' }));
  assert.ok(!M.passes(row, { call: '', kind: '', grid: 'nofix' }));
  assert.ok(M.passes(none, { call: '', kind: '', grid: 'nofix' }));
  assert.equal(M.grid4('FN31pr'), 'FN31');
  assert.equal(M.grid4('—'), '');
});

test('a hazard is its symbol alone; a whole word in name_exclude vetoes it', async () => {
  const fs = await import('node:fs');
  const { hazards } = JSON.parse(fs.readFileSync(new URL('../../src/oasis/configuration/traffic/hazards.json', import.meta.url)));
  assert.equal(M.hazardKeyOf({ symbol: '/:' }, hazards), 'fire');
  assert.equal(M.hazardKeyOf({ symbol: '\\t' }, hazards), 'tornado');
  assert.equal(M.hazardKeyOf({ symbol: '\\!' }, hazards), 'emergency');
  assert.equal(M.hazardKeyOf({ symbol: '/>', comment: 'like a tornado' }, hazards), null);   // a comment never makes one
  assert.equal(M.hazardKeyOf({ symbol: '/t' }, hazards), null);                            // the table counts
  const veto = [{ key: 'fire', symbols: [['/', ':']], name_exclude: ['test'] }];
  assert.equal(M.hazardKeyOf({ symbol: '/:', comment: 'a TEST object' }, veto), null);
  assert.equal(M.hazardKeyOf({ symbol: '/:', comment: 'testing' }, veto), 'fire');         // whole words only
  assert.equal(M.hazardKeyOf({ symbol: null }, hazards), null);
});

test('an incident fully contained is over', () => {
  assert.ok(M.contained({ comment: 'Brush fire, Containment: 100 %' }));
  assert.ok(!M.contained({ comment: 'Containment: 60%' }));
  assert.ok(!M.contained({}));
});

test('the list\'s time sections: heard now is five minutes, then the last hour, then earlier', async () => {
  const { sectionOf } = await import('../../src/oasis/plugins/traffic/web/list/list-model.js');
  assert.deepEqual([0, 300, 301, 3600, 3601].map(sectionOf), ['now', 'now', 'hour', 'hour', 'old']);
});

test('an aircraft is in an emergency by its flag or its squawk, only while it is heard', async () => {
  const { squawking } = await import('../../src/oasis/plugins/traffic/web/list/list-model.js');
  const now = 10000;
  assert.equal(squawking({ type: 'aircraft', squawk: '7700', heard_at: now - 10 }, now), true);
  assert.equal(squawking({ type: 'aircraft', emergency: true, heard_at: now - 10 }, now), true);
  assert.equal(squawking({ type: 'aircraft', squawk: '7700', heard_at: now - 301 }, now), false);     // gone quiet
  assert.equal(squawking({ type: 'aircraft', squawk: '2301', heard_at: now - 10 }, now), false);
  assert.equal(squawking({ type: 'station', emergency: true, heard_at: now - 10 }, now), false);
});

test('ALERTS: tiles for what is live or new, emergencies first then the nearest; a line per hazard type, every age', async () => {
  const { alertsOf } = await import('../../src/oasis/plugins/traffic/web/list/list-model.js');
  const now = 100000;
  const hz = (key, first, km, hazard = 'fire') => ({ r: { key, type: 'object', first_heard: now - first, heard_at: now - first }, hazard, km });
  const items = [
    hz('old-near', 90000, 5), hz('new-far', 600, 80), hz('new-near', 1800, 20), hz('nofix', 7200, null),
    hz('flood-new', 3600, 12, 'flood'),
    { r: { key: 'plane', type: 'aircraft', squawk: '7700', heard_at: now - 3 }, hazard: null, km: 200 },
    { r: { key: 'car', type: 'station', heard_at: now - 3 }, hazard: null, km: 1 },
  ];
  const { tiles, lines } = alertsOf(items, now);
  assert.deepEqual(tiles.map((x) => x.r.key), ['plane', 'flood-new', 'new-near', 'new-far']);
  assert.equal(tiles[0].live, true);
  const fire = lines.find((l) => l.key === 'fire');
  assert.equal(fire.n, 4);
  assert.equal(fire.near.r.key, 'old-near');           // the nearest of any age
  assert.equal(fire.newest, now - 600);                // when the newest was first heard
  assert.equal(lines.find((l) => l.key === 'flood').n, 1);
  // A hazard heard again long after it was posted is not new again.
  const again = { r: { key: 'x', type: 'object', first_heard: now - 90000, heard_at: now - 5 }, hazard: 'fire', km: 1 };
  assert.deepEqual(alertsOf([again], now).tiles, []);
});

test('the scope: what this station\'s radios heard, by bearing and a square-root range', async () => {
  const { R, blips, distanceKm, radius } = await import('../../src/oasis/plugins/traffic/web/panel/scope-model.js');
  assert.equal(radius(0), 0);
  assert.equal(radius(250), R);
  assert.equal(radius(9999), R);                       // beyond the outer ring: on it
  assert.ok(Math.abs(radius(62.5) - R / 2) < 1e-9);
  assert.ok(Math.abs(distanceKm(0, 0, 0, 1) - 111.19) < 0.1);
  const now = 5000, here = { lat: 45, lon: 10 };
  const rows = [
    { key: 'north', via: 'rf', type: 'station', lat: 46, lon: 10, heard_at: now - 1800 },
    { key: 'aged', via: 'rf', type: 'station', lat: 44, lon: 10, heard_at: now - 4000 },
    { key: 'east', via: 'adsb', source: 'adsb', type: 'aircraft', live: true, lat: 45, lon: 11, course: 90, squawk: '7700', heard_at: now - 2 },
    { key: 'fading', via: 'adsb', source: 'adsb', type: 'aircraft', live: true, lat: 45, lon: 12, heard_at: now - 90 },     // the bus still holds it, the list has dimmed it
    { key: 'landed', via: 'adsb', type: 'aircraft', live: false, lat: 45, lon: 9, heard_at: now - 600 },
    { key: 'internet', via: 'is', type: 'station', lat: 45.1, lon: 10, heard_at: now - 2 },
    { key: 'nofix', via: 'rf', type: 'station', heard_at: now - 2 },
  ];
  const out = blips(rows, here, 'km', now);
  assert.deepEqual(out.map((b) => b.key), ['north', 'east']);          // not APRS-IS, no position, an aircraft the bus dropped, or a station not heard for an hour; the newest last
  const [n, e] = out;
  assert.ok(Math.abs(n.x) < 0.5 && n.y < 0);                           // north is up
  assert.ok(e.x > 0 && Math.abs(e.y) < 2);
  assert.equal(n.section, 'hour');
  assert.equal(e.emergency, true);
  assert.equal(e.aircraft, true);
  assert.deepEqual(blips(rows, { lat: null, lon: null }, 'km', now), []);
  // A hazard or the emergency chip listed alone: every one with a position, any source or age.
  assert.deepEqual(blips(rows, here, 'km', now, true).map((b) => b.key).sort(), ['aged', 'east', 'fading', 'internet', 'landed', 'north']);
});

test('tracking: a callsign exactly, or a pattern with * over the whole call', async () => {
  const { callOf, tracks, trackedBy } = await import('../../src/oasis/plugins/traffic/web/list/list-model.js');
  assert.equal(tracks('N0CALL-9', 'N0CALL-9'), true);
  assert.equal(tracks('N0CALL-9', 'n0call-9'), true);                 // any case
  assert.equal(tracks('N0CALL-9', 'N0CALL'), false);                  // not a prefix: that would track a whole family by accident
  assert.equal(tracks('N0CALL-9', 'N0CALL-*'), true);
  assert.equal(tracks('N0CALL', 'N0CALL-*'), false);                  // the bare call has no SSID
  assert.equal(tracks('N0CALL', 'N0CALL*'), true);
  assert.equal(tracks('N0CALLX-1', 'N0CALL-*'), false);
  assert.equal(tracks('', 'N0CALL-*'), false);
  assert.equal(callOf({ call: '', hex: 'a1b2c3' }), 'A1B2C3');        // an aircraft with no callsign yet: its address
  // Its own entry before a wildcard: the box on the line then stops it.
  assert.equal(trackedBy('N0CALL-9', ['N0CALL-*', 'N0CALL-9']), 'N0CALL-9');
  assert.equal(trackedBy('N0CALL-7', ['N0CALL-*', 'N0CALL-9']), 'N0CALL-*');
  assert.equal(trackedBy('N0CALL-7', []), null);
  assert.equal(trackedBy('N0CALL-7', ['N0CALL-*'], ['N0CALL-7']), null);                 // left out of its pattern
  assert.equal(trackedBy('N0CALL-5', ['N0CALL-*'], ['N0CALL-7']), 'N0CALL-*');
  assert.equal(trackedBy('N0CALL-7', ['N0CALL-*', 'N0CALL-7'], ['N0CALL-7']), 'N0CALL-7');   // tracked by name wins
});

test('the scope always draws a tracked station, marked, whatever its source or age', async () => {
  const { blips } = await import('../../src/oasis/plugins/traffic/web/panel/scope-model.js');
  const now = 90000, here = { lat: 45, lon: 10 };
  const team = { key: 'team', via: 'is', type: 'station', lat: 45.2, lon: 10, heard_at: now - 30000 };
  const near = { key: 'near', via: 'rf', type: 'station', lat: 45.1, lon: 10, heard_at: now - 10 };
  const out = blips([near, team], here, 'km', now, false, [team]);
  assert.deepEqual(out.map((b) => [b.key, b.tracked]), [['near', false], ['team', true]]);       // once, and drawn last: on top
  assert.deepEqual(blips([near], here, 'km', now, false, [{ key: 'nofix', via: 'rf', heard_at: now }]).map((b) => b.key), ['near']);
});
