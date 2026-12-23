// DIAG's model: the list's sections, the lamps, the retry ladder and the
// journal with OASIS's events between its lines.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { clock, faults, fileWord, firstDown, firstRow, gateLamps, ladderLamps, rowClass, sections, stateKey, timeline, unitClass,
  unitsUp, withLines } from '../../src/oasis/web/panels/diag/model.js';

const row = (key, owner, verdict, extra = {}) => ({ key, owner, verdict, units: [], gates: [], ...extra });

test('the list reads faults first and nothing-to-run last', () => {
  const rows = [row('a', 'running', 'running'), row('b', 'nothing', 'no_device'), row('c', 'service', 'down'),
    row('d', 'operator', 'stopped'), row('e', 'system', 'safety'), row('f', 'service', 'silent')];
  const { groups, counts } = sections(rows);
  assert.deepEqual(groups.map((g) => [g.owner, g.rows.map((r) => r.key)]),
    [['service', ['c', 'f']], ['system', ['e']], ['operator', ['d']], ['running', ['a']], ['nothing', ['b']]]);
  assert.deepEqual(counts, { service: 2, system: 1, operator: 1, running: 1, nothing: 1 });
  assert.equal(firstRow(rows).key, 'c');
  assert.equal(firstRow([]), null);
  assert.equal(sections([row('a', 'running', 'running')]).counts.service, 0);
});

test('inside a section: services, then what is kept running, then core, each by the name shown', () => {
  const names = { r: 'Receiver', a: 'ADS-B', t: 'traffic', w: 'Web SSH', s: 'oasis-state', d: 'oasis-detect' };
  const rows = [row('r', 'running', 'running'), row('s', 'running', 'running', { core: true, base: true }),
    row('t', 'running', 'running', { base: true }), row('a', 'running', 'running'), row('d', 'running', 'running', { core: true }),
    row('w', 'running', 'running', { base: true })];
  const [g] = sections(rows, (r) => names[r.key]).groups;
  assert.deepEqual(g.kinds.map((k) => [k.kind, k.rows.map((r) => r.key)]),
    [['service', ['a', 'r']], ['base', ['t', 'w']], ['core', ['d', 's']]]);       // traffic before Web SSH: case does not sort
  assert.deepEqual(g.rows.map((r) => r.key), ['a', 'r', 't', 'w', 'd', 's']);
  assert.equal(firstRow(rows, (r) => names[r.key]).key, 'a');
  // A kind with nothing in the section has no line.
  assert.deepEqual(sections([row('s', 'service', 'down', { core: true })]).groups[0].kinds.map((k) => k.kind), ['core']);
});

test('a row wears its owner, and silent is amber: it runs', () => {
  assert.equal(rowClass(row('a', 'service', 'down')), 'down');
  assert.equal(rowClass(row('a', 'service', 'silent')), 'warn');
  assert.equal(rowClass(row('a', 'operator', 'stopped')), 'plain');      // a choice takes no colour
  assert.equal(rowClass(row('a', 'nothing', 'absent')), 'none');
  assert.equal(stateKey(row('a', 'system', 'paused')), 'state.paused');
  assert.equal(stateKey(row('a', 'nothing', 'absent')), 'state.no_device');
  assert.equal(stateKey(row('a', 'system', 'something_new')), 'diag.state.unknown');
});

test('the lamps: a skipped gate is dark like one never reached, and the held one is marked', () => {
  const r = row('a', 'operator', 'stopped', { held: 'operator',
    gates: [['installed', 'yes'], ['connected', 'skip'], ['operator', 'no'], ['units', 'off'], ['data', 'wait']] });
  assert.deepEqual(gateLamps(r).map((g) => [g.lamp, g.held]),
    [['yes', false], ['off', false], ['no', true], ['off', false], ['wait', false]]);
  assert.equal(gateLamps(r)[1].answer, 'skip');                          // the word under it still says why
});

test('units: how many run, the first one down, and their colours', () => {
  const r = row('a', 'service', 'down', { units: [{ unit: 'tnc', active: 'failed' }, { unit: 'bridge', active: 'inactive' },
    { unit: 'pat', active: 'active' }, { unit: 'x', active: null }] });
  assert.deepEqual(unitsUp(r), { n: 1, of: 4 });
  assert.equal(firstDown(r).unit, 'tnc');
  assert.deepEqual(r.units.map(unitClass), ['down', 'none', 'up', 'none']);
  assert.equal(firstDown(row('a', 'running', 'running', { units: [{ unit: 'pat', active: 'activating' }] })), null);
});

test('the ladder lights a lamp per attempt and the clock reads m:ss', () => {
  assert.deepEqual(ladderLamps(0), [false, false, false, false, false]);
  assert.deepEqual(ladderLamps(3), [true, true, true, false, false]);
  assert.deepEqual(ladderLamps(9), [true, true, true, true, true]);
  assert.equal(clock(252), '4:12');
  assert.equal(clock(5), '0:05');
  assert.equal(clock(null), '');
});

test('the timeline puts what OASIS did before the lines it caused', () => {
  const lines = [{ t: 100.2, unit: 'tnc', msg: 'went down', suspect: true }, { t: 106.5, unit: 'tnc', msg: 'version', suspect: false },
    { t: 106.6, unit: 'pat', msg: 'busy', suspect: true }];
  const events = [{ t: 106.9, topic: 'service.start' }, { t: 90, topic: 'hardware.intent' }];
  const all = timeline(lines, events, { first: 2 });
  assert.deepEqual(all.map((i) => (i.kind === 'event' ? i.env.topic : i.msg)),
    ['hardware.intent', 'went down', 'service.start', 'version', 'busy']);
  assert.equal(all[4].first, true);
  // One unit alone, or the lines that stand out: OASIS's events stay.
  assert.deepEqual(timeline(lines, events, { unit: 'pat' }).map((i) => i.msg || i.env.topic), ['hardware.intent', 'service.start', 'busy']);
  assert.deepEqual(timeline(lines, events, { level: 'problems' }).filter((i) => i.kind === 'line').map((i) => i.msg), ['went down', 'busy']);
});

test('the tab tag counts the services at fault, and down is worse than silent', () => {
  const r = (owner, verdict) => ({ key: verdict, owner, verdict });
  assert.deepEqual(faults([r('running', 'running'), r('operator', 'stopped'), r('system', 'paused'), r('nothing', 'absent')]),
    { n: 0, level: null });                                        // a choice, a wait and no hardware are not faults
  assert.deepEqual(faults([r('service', 'silent'), r('running', 'running')]), { n: 1, level: 'warn' });
  assert.deepEqual(faults([r('service', 'silent'), r('service', 'down')]), { n: 2, level: 'down' });
});

test('followed lines join the journal once, and the oldest go past the limit', () => {
  const line = (t, msg, unit = 'pat.service') => ({ t, unit, msg });
  const journal = { key: 'winlink', lines: [line(1, 'a'), line(2, 'b'), line(3, 'c')], first: 1 };
  const more = withLines(journal, [line(3, 'c'), line(4, 'd')]);            // the read and the stream overlap
  assert.deepEqual(more.lines.map((l) => l.msg), ['a', 'b', 'c', 'd']);
  assert.equal(more.first, 1);
  assert.equal(journal.lines.length, 3);                                    // never changed in place
  assert.deepEqual(withLines(journal, [line(3, 'c', 'ax25.service')]).lines.length, 4);     // another unit's is another line
  const cut = withLines(journal, [line(4, 'd')], 3);
  assert.deepEqual(cut.lines.map((l) => l.msg), ['b', 'c', 'd']);
  assert.equal(cut.first, 0);                                               // FIRST ERROR moved with its line
  assert.equal(withLines(journal, [line(4, 'd'), line(5, 'e')], 3).first, null);   // and goes when its line does
});

test("a host file's one word", () => {
  assert.equal(fileWord({ state: 'missing', generated: null }), 'missing');
  assert.equal(fileWord({ state: 'as_started', generated: 'differs' }), 'differs');
  assert.equal(fileWord({ state: 'changed', generated: 'differs' }), 'differs');
  assert.equal(fileWord({ state: 'as_started', generated: 'same' }), 'as_generated');
  assert.equal(fileWord({ state: null, generated: 'same' }), 'as_generated');      // its unit never started
  assert.equal(fileWord({ state: 'changed', generated: 'same' }), 'changed');      // written again, not yet started on it
  assert.equal(fileWord({ state: 'as_started', generated: null }), 'as_started');
});

test('PRESENT says no: a device connected was here and is gone, amber whatever the row', () => {
  const r = row('a', 'nothing', 'absent', { held: 'present', gates: [['installed', 'yes'], ['connected', 'yes'], ['present', 'no'], ['operator', 'off']] });
  assert.deepEqual(gateLamps(r).map((g) => g.gone), [false, false, true, false]);
  const never = row('b', 'nothing', 'no_device', { held: 'connected', gates: [['installed', 'yes'], ['connected', 'no'], ['present', 'off']] });
  assert.ok(!gateLamps(never).some((g) => g.gone));
});
