// What a feature plan says (web/js/feature-plan-model.js): a plain install
// runs at once; anything else is shown, in the order it is read.
import test from 'node:test';
import assert from 'node:assert';

import { lines, needsConfirm } from '../../src/oasis/web/js/feature-plan-model.js';

const f = (id, title) => ({ id, title });
const plan = (extra) => ({ feature: 'rx', selected: true, install: [], remove: [], choose: [], refused_by: [], ...extra });

test('a plain install runs at once; more installs, a choice or any removal are shown', () => {
  assert.strictEqual(needsConfirm(plan({ install: [f('rx', 'RADIO')] })), false);
  assert.strictEqual(needsConfirm(plan({ install: [f('radio', 'SDR radio support'), f('rx', 'RADIO')] })), true);
  assert.strictEqual(needsConfirm(plan({ choose: [{ need: 'sdr', providers: [] }] })), true);
  assert.strictEqual(needsConfirm(plan({ selected: false, remove: [f('rx', 'RADIO')] })), true);
});

test('the lines name the feature and what comes with it', () => {
  const p = plan({ install: [f('radio', 'SDR radio support'), f('traffic', 'Traffic'), f('rx', 'RADIO')] });
  assert.deepStrictEqual(lines(p).out, [['setup.plan.also_install', { feature: 'RADIO', names: 'SDR radio support, Traffic' }]]);
});

test('a refusal says who needs it, and nothing else', () => {
  const p = plan({ feature: 'pluto', selected: false, refused_by: [f('radio', 'SDR radio support')] });
  assert.deepStrictEqual(lines(p).out, [['setup.plan.refused', { feature: 'pluto', names: 'SDR radio support' }]]);
});

test('a removal with a cascade names what goes with it; a single one just asks', () => {
  const cascade = plan({ feature: 'nwr', selected: false, remove: [f('nwr', 'NWR'), f('traffic', 'Traffic')] });
  assert.deepStrictEqual(lines(cascade).out, [['setup.plan.also_remove', { feature: 'NWR', names: 'Traffic' }]]);
  const one = plan({ feature: 'nwr', selected: false, remove: [f('nwr', 'NWR')] });
  assert.deepStrictEqual(lines(one).out, [['setup.plan.remove_one', { feature: 'NWR' }]]);
});
