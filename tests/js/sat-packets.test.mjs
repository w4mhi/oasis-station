// The packets heard through a satellite (plugins/satellites/web/map/packets-model.js):
// where each says its sender is, and the bench's counts.
import test from 'node:test';
import assert from 'node:assert';

const P = await import('../../src/oasis/plugins/satellites/web/map/packets-model.js');
const near = (a, b, eps = 1e-3) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test('plain positions, with and without a timestamp, ambiguity spaces as zero', () => {
  let p = P.position('CQ', '=4730.00N/12200.00W-hello');
  near(p.lat, 47.5); near(p.lon, -122);
  p = P.position('APRS', '@092345z3325.40S/01152.10E>moving');
  near(p.lat, -(33 + 25.4 / 60)); near(p.lon, 11 + 52.1 / 60);
  p = P.position('APRS', '!3955.  N/10500.  W-');
  near(p.lat, 39 + 55 / 60); near(p.lon, -105);
  assert.equal(P.position('APRS', '>status only'), null);
  assert.equal(P.position('APRS', ':N0CALL-9 :hi{1'), null);
});

test('compressed positions', () => {
  // The APRS 1.0.1 spec's example: 49 30.00N 072 45.00W.
  const p = P.position('APRS', '!/5L!!<*e7>7P[');
  near(p.lat, 49.5, 1e-3); near(p.lon, -72.75, 1e-3);
});

test('Mic-E: the latitude in the destination, the longitude in the info', () => {
  // 33 25.64N, 112 07.74W: S32U (33 25.N), V (6, and +100 to the longitude), T (4, west);
  // ( 112-100, _ 67-60 = 7 minutes, f 74 hundredths.
  const p = P.position('S32UVT-1', '`(_fn"Oj/');
  near(p.lat, 33 + 25.64 / 60, 1e-4); near(p.lon, -(112 + 7.74 / 60), 1e-4);
});

test('distance, bearing and the foot', () => {
  const home = { lat: 47.5, lon: -122 };
  near(P.km(home, { lat: 48.5, lon: -122 }), 111.19, 0.05);
  near(P.bearing(home, { lat: 48.5, lon: -122 }), 0, 1e-6);
  near(P.bearing(home, { lat: 47.5, lon: -121 }), 89.63, 0.05);
  const list = [{ src: 'N0CALL-7', path: 'RS0ISS*', pos: { lat: 33, lon: -112 } }, { src: 'N0CALL-7', path: 'RS0ISS*' },
    { src: 'N0CALL', path: '' , pos: home }];
  const c = P.counts(list, home);
  assert.deepEqual([c.stations, c.packets, c.digipeated], [2, 3, 2]);
  assert.ok(c.farthest > 1750 && c.farthest < 1900, c.farthest);
  assert.equal(P.counts([], home).farthest, null);
  assert.ok(P.digipeated('WIDE1-1,RS0ISS*') && !P.digipeated('ARISS'));
});
