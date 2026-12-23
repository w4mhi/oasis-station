// A press that must be made twice (js/two-press.js): STOP on a service.
import test from 'node:test';
import assert from 'node:assert/strict';
import { ARM_MS, confirmPress, isArmed } from '../../src/oasis/web/js/two-press.js';

function setup() {
  const clock = { t: 10000 };
  const timers = [];
  const button = { dataset: {}, textContent: 'STOP' };
  let restored = 0;
  const press = () => confirmPress(button, 'STOP?', () => { restored += 1; button.textContent = 'STOP'; },
    { now: () => clock.t, later: (fn) => timers.push(fn) });
  return { clock, timers, button, press, restored: () => restored };
}

test('the first press only asks, the second confirms', () => {
  const s = setup();
  assert.equal(s.press(), false);
  assert.equal(s.button.textContent, 'STOP?');
  assert.equal(isArmed(s.button, s.clock.t), true);
  s.clock.t += 1500;
  assert.equal(s.press(), true);
  assert.equal(s.button.textContent, 'STOP');                // its word back at once, not CONFIRM until a redraw
  assert.equal(isArmed(s.button, s.clock.t), false);         // spent: a third press asks again
  assert.equal(s.press(), false);
});

test('left alone, it goes back and the next press asks again', () => {
  const s = setup();
  s.press();
  s.clock.t += ARM_MS + 100;
  s.timers.forEach((fn) => fn());
  assert.equal(s.restored(), 1);
  assert.equal(s.button.textContent, 'STOP');
  assert.equal(s.press(), false);                            // too late to count as the second
});

test('a timer from an earlier arming does not undo a later one', () => {
  const s = setup();
  s.press();                                                 // armed at 10000
  s.clock.t += ARM_MS + 100;
  s.press();                                                 // expired, so armed again, now
  s.timers[0]();                                             // the first arming's timer fires late
  assert.equal(s.restored(), 0);                             // (no confirming press: nothing restored)
  assert.equal(isArmed(s.button, s.clock.t), true);
});

test('a button never armed is not armed', () => {
  assert.equal(isArmed({ dataset: {} }), false);
  assert.ok(ARM_MS >= 3000 && ARM_MS <= 6000);
});
