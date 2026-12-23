// The Tools pages' arithmetic: the antenna presets and the gray line's times.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { WORLD, presets } from '../../src/oasis/web/static/tools/antenna-bands.js';

test('presets are the plan\'s band centres, or what every region shares', () => {
  const plan = [{ label: '2m', lo: 144e6, hi: 146e6 }, { label: '40m', lo: 7e6, hi: 7.2e6 },
    { label: '2200m', lo: 135700, hi: 137800 }, { label: '13cm', lo: 2300e6, hi: 2450e6 }];
  assert.deepEqual(presets(plan), [{ label: '40m', f: 7.1 }, { label: '2m', f: 145 }]);
  assert.equal(presets(null), WORLD);
  assert.equal(presets([]), WORLD);
});

test('gray line: noon across midnight UTC, and a time rounded into the next hour', () => {
  const src = readFileSync(new URL('../../src/oasis/web/static/tools/grayline.js', import.meta.url), 'utf8');
  const fn = (name) => src.match(new RegExp(`^function ${name}\\([\\s\\S]*?^}`, 'm'))[0];
  const G = new Function(`${fn('fmtUTC')}${fn('daylightHours')}${fn('solarNoon')} return { fmtUTC, solarNoon };`)();
  assert.equal(G.solarNoon({ sunrise: 14, sunset: 1 }), 19.5);
  assert.equal(G.solarNoon({ sunrise: 6, sunset: 18 }), 12);
  assert.equal(G.solarNoon({ sunrise: 18, sunset: 8 }), 1);
  assert.equal(G.solarNoon({ sunrise: null, sunset: null }), null);
  assert.equal(G.fmtUTC(5 + 59 / 60 + 58 / 3600), '06:00 UTC');
  assert.equal(G.fmtUTC(23.9999), '00:00 UTC');
});
