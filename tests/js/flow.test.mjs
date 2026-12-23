// A flow in words: the lead and the reading, joined where there is no bar.
import test from 'node:test';
import assert from 'node:assert';

const { flowText } = await import('../../src/oasis/web/js/flow.js');
const t = (key, vars) => `${key}${JSON.stringify(vars)}`;

test('the lead and the reading join; either may be missing', () => {
  assert.equal(flowText({ lead: { key: 'nwr.lead', vars: { db: '20' } }, reading: { key: 'nwr.reading', vars: { ch: 'WX7' } } }, t),
    'nwr.lead{"db":"20"} · nwr.reading{"ch":"WX7"}');
  assert.equal(flowText({ lead: null, reading: { key: 'aprs.reading', vars: { khz: 48 } } }, t), 'aprs.reading{"khz":48}');
  assert.equal(flowText(null, t), '');
});
