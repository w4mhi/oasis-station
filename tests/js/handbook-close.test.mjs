/*
 * The handbook's CLOSE (web/static/handbook/handbook.js): where it goes when the browser
 * will not close the tab. The station's own screen has no tabs and no back button.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { homeUrl } from '../../src/oasis/web/static/handbook/handbook.js';

const store = (v) => ({ getItem: () => v });

test("CLOSE falls back to the station's home: the dashboard, or the kiosk that opened it", () => {
  assert.equal(homeUrl(store(null)), '/');
  assert.equal(homeUrl(store('/plugins/kiosk/')), '/plugins/kiosk/');
  assert.equal(homeUrl(store('https://elsewhere.example/')), '/');             // never off the station
  assert.equal(homeUrl({ getItem: () => { throw new Error('blocked'); } }), '/');
});
