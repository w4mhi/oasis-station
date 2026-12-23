// The tall APRS card's extra lines (plugins/kiosk/web/core/aprs-more.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { digipeaters, lastWx, pathText, wxLines } from '../../src/oasis/plugins/kiosk/web/core/aprs-more.js';

test('the path: the digipeaters that relayed it, aliases left out; none is direct', () => {
  assert.deepEqual(pathText(['N0CALL-2*', 'WIDE1*', 'WIDE2-1']), { direct: false, via: ['N0CALL-2'] });
  assert.deepEqual(pathText(['WIDE1-1', 'WIDE2-1']), { direct: true, via: [] });
  assert.deepEqual(pathText([]), { direct: true, via: [] });
  assert.equal(pathText(null), null);
});

test('digipeaters of the last hour, by stations carried, most first', () => {
  const now = 10000;
  const rows = [
    { heard_at: now - 60, path: ['N0CALL-2*', 'WIDE2*'] }, { heard_at: now - 120, path: ['N0CALL-2*'] },
    { heard_at: now - 300, path: ['N0CALL-3*', 'N0CALL-2*'] }, { heard_at: now - 4000, path: ['N0CALL-4*'] },
    { heard_at: now - 10, path: ['TCPIP*'] }, { heard_at: now - 10, path: null }];
  assert.deepEqual(digipeaters(rows, now), [['N0CALL-2', 3], ['N0CALL-3', 1]]);
});

test('the last weather station heard', () => {
  const rows = [{ call: 'A', heard_at: 5, wx: { temp_f: 50 } }, { call: 'B', heard_at: 9, wx: null }, { call: 'C', heard_at: 7, wx: { temp_f: 60 } }];
  assert.equal(lastWx(rows).call, 'C');
  assert.equal(lastWx([{ heard_at: 1 }]), null);
});

test('weather in the station\'s units', () => {
  const wx = { temp_f: 54, wind_mph: 8, wind_dir: 180, gust_mph: 12, humidity: 82, pressure_hpa: 1016.2, rain_1h_in: 0.02, rain_24h_in: null };
  assert.deepEqual(wxLines(wx, false), { main: '54 °F · S 8 mph', more: '82 % · 1016 hPa · rain 0.02 in' });
  assert.deepEqual(wxLines(wx, true), { main: '12 °C · S 13 km/h', more: '82 % · 1016 hPa · rain 0.5 mm' });
  assert.deepEqual(wxLines({ temp_f: null, wind_mph: null }, false), { main: '', more: '' });
});

test('the card\'s source: RF while the feed has its device, APRS-IS while it has none', async () => {
  const { sourceOf } = await import('../../src/oasis/plugins/kiosk/web/core/aprs-more.js');
  const gw = { installed: true, state: 'active' };
  assert.equal(sourceOf(gw, { installed: true, state: 'active' }), 'rf');
  assert.equal(sourceOf(gw, { installed: true, state: 'stopped' }), 'rf');       // stopped by the operator: still its RF
  assert.equal(sourceOf(gw, { installed: true, state: 'no_device' }), 'is');
  assert.equal(sourceOf(gw, { installed: false }), 'is');                        // no feed at all: IS is all there is
  assert.equal(sourceOf(gw, null), 'is');
  assert.equal(sourceOf({ installed: false }, null), 'rf');                      // no GrayWolf: the card says NOT INSTALLED
  assert.equal(sourceOf(null, null), 'rf');
});
