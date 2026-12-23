// The guardian strip (web/js/guardian.js): what it says for each of safety's
// states, and that it says nothing when there is nothing to say.
import test from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

const WEB = new URL('../../src/oasis/web/', import.meta.url).href;
register(`data:text/javascript,${encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith('/')) return { url: new URL('.' + spec, ${JSON.stringify(WEB)}).href, shortCircuit: true };
  return next(spec, ctx);
}`)}`);

const { describe } = await import('../../src/oasis/web/js/guardian.js');

test('nothing to say: no strip', () => {
  assert.equal(describe(null), null);
  assert.equal(describe({ mode: 'ok', warnings: [] }), null);
});

test('a countdown is red (stopping is under way), counts down from what was sent, and offers CANCEL', () => {
  const s = describe({ mode: 'armed', reason: 'temp_c', value: 82.14, seconds_left: 30 }, 27);
  assert.equal(s.level, 'down');
  assert.equal(s.key, 'safety.armed');
  assert.equal(s.vars.n, 27);
  assert.equal(s.cancel, true);
  assert.equal(describe({ mode: 'armed', reason: 'cpu_pct', value: 97, seconds_left: 30 }).vars.n, 30);
});

test('cancelled is amber without CANCEL; stopped is red', () => {
  assert.deepEqual([describe({ mode: 'cooldown', reason: 'mem_pct', value: 95 }).level, describe({ mode: 'cooldown' }).cancel], ['warn', false]);
  const down = describe({ mode: 'tripped', reason: 'temp_c', value: 86, hard: true });
  assert.equal(down.level, 'down');
  assert.equal(down.key, 'safety.tripped_hard');
  assert.equal(describe({ mode: 'tripped', reason: 'temp_c', value: 81 }).key, 'safety.tripped');
});

test('a standing warning (disk, undervoltage) is said, never a stop', () => {
  const s = describe({ mode: 'ok', warnings: ['disk_pct', 'under_voltage'] });
  assert.equal(s.level, 'warn');
  assert.equal(s.key, 'safety.strip.warning');
  assert.equal(s.cancel, false);
});

test('the battery counts down to a poweroff in volts; its floor shuts down with no CANCEL', () => {
  const s = describe({ mode: 'armed', reason: 'battery', value: 12.3, seconds_left: 60 }, 42);
  assert.equal(s.key, 'safety.armed_poweroff');
  assert.equal(s.cancel, true);
  assert.equal(s.vars.n, 42);
  const floor = describe({ mode: 'tripped', reason: 'battery_floor', value: 11.8, hard: true });
  assert.equal(floor.key, 'safety.tripped_poweroff');
  assert.equal(floor.cancel, false);
});
