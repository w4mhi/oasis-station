// The ICS forms' Winlink round trip: what each form sends (rms-forms.js) and
// the reader that loads a received one back (rms-form-import.js). Every field a
// form emits must come back through the reader into the same field.
import test from 'node:test';
import assert from 'node:assert';
import { readFileSync } from 'node:fs';

const R = await import('../../src/oasis/countries/us/web/ics/common/rms-form-import.js');
const F = await import('../../src/oasis/countries/us/web/ics/common/rms-forms.js');

const ICS = new URL('../../src/oasis/countries/us/web/ics/', import.meta.url);
const page = (n) => readFileSync(new URL(`ics-${n}/ics-${n}.js`, ICS), 'utf8');
const ST = { call: 'n0call', grid: 'EM66' };
const NOW = new Date(2026, 7, 27, 14, 30, 5);
const TAB = '\t';

function xml(vars, params) {
  const p = { display_form: 'ICS205 Radio Plan_Viewer.html', senders_callsign: 'N0CALL', reply_template: '', ...params };
  const body = (k) => Object.entries(k).map(([n, v]) => `    <${n}>${v}</${n}>`).join('\n');
  return `<?xml version="1.0"?>\n<RMS_Express_Form>\n  <form_parameters>\n${body(p)}\n  </form_parameters>\n`
    + `  <variables>\n${body(vars)}\n  </variables>\n</RMS_Express_Form>`;
}

// ── the reader ──────────────────────────────────────────────────────────────

const FULL205 = xml({
  msgsender: 'N0CALL',
  incident_name: 'County Exercise',
  activitydatetime2: '2026-08-27 14:30',
  datefrom: '2026-08-27', dateto: '2026-08-28', timefrom: '0800', timeto: '2000',
  zonegrp1: 'Z1', ch1: '1', function1: 'Command', channelname1: 'CMD-1',
  assignment1: 'EOC', rx1: '146.520', nwmode1: 'W', rxtone1: '100.0',
  tx1: '146.520', tnwmode1: 'W', txtone1: '100.0', mode1: 'A', remarks1: 'simplex',
  zonegrp2: 'Z1', ch2: '2', function2: 'Tactical', channelname2: 'TAC-1',
  assignment2: 'Shelter 3', rx2: '147.100', nwmode2: 'N', rxtone2: '',
  tx2: '147.700', tnwmode2: 'N', txtone2: '103.5', mode2: 'A', remarks2: '',
  specialinstructions: 'Monitor CMD-1 at all times',
  preparedname: 'A. Operator', activitydatetime1: '2026-08-27 13:00',
  iap_page: '3 of 7',
  templateversion: 'ICS205- v 19.5',
});

test('parses form parameters and variables', () => {
  const p = R.parseRmsForm(FULL205);
  assert.equal(p.ok, true);
  assert.equal(p.displayForm, 'ICS205 Radio Plan_Viewer.html');
  assert.equal(p.senderCall, 'N0CALL');
  assert.equal(p.templateVersion, 'ICS205- v 19.5');
  assert.equal(p.vars.incident_name, 'County Exercise');
});

test('decodes the entities a sender escapes, and leaves unknown ones alone', () => {
  const p = R.parseRmsForm(xml({ incident_name: 'Rock &amp; Roll &lt;test&gt;', ch1: '1' }));
  assert.equal(p.vars.incident_name, 'Rock & Roll <test>');
  assert.equal(R.decodeEntities('&#65;&#x42;'), 'AB');
  assert.equal(R.decodeEntities('100 &deg; &amp; rising'), '100 &deg; & rising');
});

test('rejects a document that is not an RMS form, or has no variables', () => {
  assert.match(R.parseRmsForm('<html><body>hello</body></html>').error, /not an RMS_Express_Form/);
  assert.match(R.parseRmsForm('<RMS_Express_Form><form_parameters></form_parameters></RMS_Express_Form>').error,
    /no <variables>/);
});

test('recognises an ICS-205 by its display form, and by shape when unlabelled', () => {
  assert.equal(R.isIcs205(R.parseRmsForm(FULL205)), true);
  assert.equal(R.isIcs205(R.parseRmsForm(xml({ ch1: '1', rx1: '146.520' }, { display_form: '' }))), true);
  assert.equal(R.isIcs205(R.parseRmsForm(xml({ msgbody: 'x' }, { display_form: 'ICS213_Initial.html' }))), false);
});

test('ICS-205 header: the operational period lands in its own date and time fields', () => {
  const plan = R.toIcs205Plan(R.parseRmsForm(FULL205).vars);
  assert.equal(plan['f-inc'], 'County Exercise');
  assert.equal(plan['f-dp'], '2026-08-27');
  assert.equal(plan['f-tp'], '14:30');
  // f-df Date From, f-dt Date To, f-tf Time From, f-tt Time To (the page's labels).
  assert.equal(plan['f-df'], '2026-08-27');
  assert.equal(plan['f-dt'], '2026-08-28');
  assert.equal(plan['f-tf'], '0800');
  assert.equal(plan['f-tt'], '2000');
  assert.equal(plan['f-special'], 'Monitor CMD-1 at all times');
  assert.equal(plan['f-pn'], 'A. Operator');
  assert.equal(plan['f-pg'], '3 of 7');
  assert.equal(R.toIcs205Plan({ activitydatetime2: '2026-08-27' })['f-tp'], '');
});

test('ICS-205 channels come back in order with frequency and bandwidth rejoined', () => {
  const plan = R.toIcs205Plan(R.parseRmsForm(FULL205).vars);
  assert.equal(plan.channels.length, 2);
  assert.equal(plan.channels[0].name, 'CMD-1');
  assert.equal(plan.channels[0].rxfreq, '146.520 W');
  assert.equal(plan.channels[1].txfreq, '147.700 N');
  assert.equal(plan.channels[1].rxtone, '');
  const bare = R.toIcs205Plan({ ch1: '1', rx1: '146.520', tx1: '' });
  assert.equal(bare.channels[0].rxfreq, '146.520');
  assert.equal(bare.channels[0].txfreq, '');
});

test('row scanning stops at the first gap and drops empty rows', () => {
  const plan = R.toIcs205Plan({ ch1: '1', channelname1: 'A', ch2: '', channelname2: '', ch4: '4', channelname4: 'D' });
  assert.equal(plan.channels.length, 1);
  assert.equal(plan.channels[0].name, 'A');
});

test('importIcs205: the XML path, a refusal by name, junk with a reason', () => {
  const r = R.importIcs205(FULL205);
  assert.equal(r.ok, true);
  assert.equal(r.source, 'xml');
  assert.equal(r.sender, 'N0CALL');
  assert.match(R.importIcs205(xml({ msgbody: 'x' }, { display_form: 'ICS213_Initial.html' })).error,
    /ICS213_Initial\.html/);
  const junk = R.importIcs205('just some notes I typed');
  assert.equal(junk.ok, false);
  assert.ok(junk.error.length > 0);
});

test('importIcs205 falls back to the tab-delimited body', () => {
  const body = [
    `1. Incident Name:${TAB}County Exercise`,
    `Date & Time Prepared:${TAB}2026-08-27 13:00`,
    `From:${TAB}2026-08-27${TAB}0800`,
    `To:${TAB}2026-08-28${TAB}2000`,
    ['ZONE GRP:', 'CH #', 'FUNCTION', 'CHANNEL NAME', 'ASSIGNMENT', 'RX FREQ',
      'N or W', 'RX TONE', 'TX FREQ', 'N or W', 'TX TONE', 'MODE', 'REMARKS'].join(TAB),
    ['Z1', '1', 'Command', 'CMD-1', 'EOC', '146.520', 'W', '100.0', '146.520', 'W', '100.0', 'A', 'simplex'].join(TAB),
  ].join('\n');
  const r = R.importIcs205(body);
  assert.equal(r.ok, true);
  assert.equal(r.source, 'body');
  assert.equal(r.plan['f-inc'], 'County Exercise');
  assert.deepStrictEqual([r.plan['f-df'], r.plan['f-tf'], r.plan['f-dt'], r.plan['f-tt']],
    ['2026-08-27', '0800', '2026-08-28', '2000']);
  assert.equal(r.plan.channels[0].rxfreq, '146.520 W');
});

test('nothing throws on hostile or empty input', () => {
  for (const bad of ['', null, undefined, '<RMS_Express_Form>', ' ', '<'.repeat(5000)]) {
    for (const fn of [R.importIcs205, R.importIcs213, R.importIcs214, R.importIcs309]) {
      assert.doesNotThrow(() => fn(bad));
    }
  }
});

test('ICS-213 refuses a different template', () => {
  const r = R.importIcs213(xml({ ch1: '1' }, { display_form: 'ICS205 Radio Plan_Viewer.html' }));
  assert.equal(r.ok, false);
  assert.match(r.error, /not an ICS-213/);
});

test('an ISO date is not torn apart by the operational-period split', () => {
  const p = R.splitOpPeriod('2026-08-27 08:00 - 2026-08-27 20:00');
  assert.equal(p.df, '2026-08-27');
  assert.equal(p.dt, '2026-08-27');
  assert.deepStrictEqual(R.splitStation('N0CALL #12'), { call: 'N0CALL', num: '12' });
  assert.deepStrictEqual(R.splitStation('N0CALL'), { call: 'N0CALL', num: '' });
});

// ── what each form sends, read back ─────────────────────────────────────────

const V213 = {
  'f-inc': 'County Exercise', 'f-to': 'EOC', 'f-from': 'Shelter 3', 'f-subj': 'Generator fuel',
  'f-date': '2026-08-27', 'f-time': '1430L', 'f-msg': 'Need 40 gal diesel by 1800 & a <pump>.',
  'f-appr-name': 'A. Operator', 'f-appr-pos': 'Shelter Manager',
};

test('ICS-213 initial: subject, body, attachment name, and the XML round trips', () => {
  const m = F.ics213Message(V213, ST, NOW);
  assert.equal(m.to, '');
  assert.equal(m.subject, 'ICS-213: Generator fuel - 2026-08-27 1430L');
  assert.ok(m.body.startsWith('GENERAL MESSAGE (ICS 213)\n1. Incident Name: County Exercise'));
  assert.ok(!m.body.includes('9. Reply:'), 'no empty reply block on an outbound message');
  assert.equal(m.attachments.length, 1);
  assert.equal(m.attachments[0].name, 'RMS_Express_Form_ICS213_Initial_Viewer.xml');
  assert.equal(m.attachments[0].type, 'application/xml');
  const xmlText = m.attachments[0].content;
  assert.match(xmlText, /<display_form>ICS213_Initial_Viewer\.html<\/display_form>/);
  assert.match(xmlText, /<msgisreply>False<\/msgisreply>/);
  assert.match(xmlText, /<senders_callsign>N0CALL<\/senders_callsign>/);
  assert.match(xmlText, /<grid_square>EM66<\/grid_square>/);
  assert.match(xmlText, /<submission_datetime>20260827143005<\/submission_datetime>/);
  assert.match(xmlText, /<timestamp>202608271430<\/timestamp>/);
  const r = R.importIcs213(xmlText);
  assert.equal(r.ok, true);
  assert.equal(r.sender, 'N0CALL');
  for (const [id, val] of Object.entries(V213)) assert.equal(r.plan[id], val, id);
});

test('ICS-213 reply: the SendReply attachment, blocks 9-10 in the body, reply round trips', () => {
  const v = { ...V213, 'f-reply': 'Fuel truck dispatched 1520.', 'f-rep-name': 'B. Logistics',
    'f-rep-pos': 'Logistics', 'f-rep-dt': '20260827 1520L', 'f-rep-sig': 'BL' };
  const m = F.ics213Message(v, ST, NOW);
  assert.equal(m.attachments[0].name, 'RMS_Express_Form_ICS213_SendReply_Viewer.xml');
  assert.match(m.attachments[0].content, /<msgisreply>True<\/msgisreply>/);
  assert.ok(m.body.includes('9. Reply:\n\nFuel truck dispatched 1520.'));
  assert.ok(m.body.includes('    Signature: BL'), 'the signature travels in the body only');
  const r = R.importIcs213(m.attachments[0].content);
  assert.equal(r.plan['f-reply'], 'Fuel truck dispatched 1520.');
  assert.equal(r.plan['f-rep-name'], 'B. Logistics');
  assert.equal(r.plan['f-rep-pos'], 'Logistics');
  assert.equal(r.plan['f-rep-dt'], '20260827 1520L');
});

test('ICS-213 with neither subject nor message sends nothing', () => {
  assert.equal(F.ics213Message({ 'f-inc': 'x' }, ST, NOW), null);
  assert.equal(F.ics213Message({ 'f-msg': 'x' }, ST, NOW).subject, 'ICS-213: (no subject)');
});

test('ICS-214: subject, body, attachment, and both tables round trip', () => {
  const v = { 'f-inc': 'County Exercise', 'f-df': '2026-08-27', 'f-tf': '0800', 'f-dt': '2026-08-27',
    'f-tt': '2000', 'f-name': 'A. Operator', 'f-pos': 'RADO', 'f-agency': 'ARES', 'f-pn': 'A. Operator' };
  const res = [{ name: 'C. Radio', pos: 'Operator', agency: 'ARES' }, { name: 'D. Log', pos: 'Logger', agency: 'RACES' }];
  const act = [{ dt: '20260827 0815L', act: 'Net opened' }, { dt: '20260827 0930L', act: 'Shelter 3 checked in' }];
  const m = F.ics214Message(v, res, act, ST, NOW);
  assert.equal(m.subject, 'ICS 214 - County Exercise - A. Operator - 2026-08-27 0800');
  assert.equal(m.attachments[0].name, 'RMS_Express_Form_ICS214_Viewer.xml');
  assert.ok(m.body.includes(`C. Radio${TAB}Operator${TAB}ARES`));
  assert.ok(m.body.includes(`Express Sending Station:${TAB}N0CALL`));
  const r = R.importIcs214(m.attachments[0].content);
  assert.equal(r.ok, true);
  for (const id of Object.keys(v)) assert.equal(r.plan[id], v[id], id);
  assert.deepStrictEqual(r.plan.res, res);
  assert.deepStrictEqual(r.plan.act, act);
  assert.equal(F.ics214Message({}, [{}], [{}], ST, NOW), null);
});

test('Form 309: subject, body, attachment, and the log round trips with message numbers', () => {
  const v = { 'f-inc': 'County Exercise', 'f-net': 'County ARES Net', 'f-op-name': 'A. Operator',
    'f-op-call': 'n1call', 'f-prep-dt': '20260827 2005L',
    'f-df': '2026-08-27', 'f-tf': '0800', 'f-dt': '2026-08-27', 'f-tt': '2000' };
  const rows = [
    { time: '0815L', msg: 'Net check-in', fcs: 'N0CALL', fmn: '1', tcs: 'N2CALL', tmn: '7' },
    { time: '0820L', msg: 'Traffic passed', fcs: 'N3CALL', fmn: '', tcs: 'N0CALL', tmn: '' },
  ];
  const m = F.ics309Message(v, rows, ST, NOW);
  // The form's operator callsign wins over the station's.
  assert.equal(m.subject, 'Form 309 - County ARES Net - A. Operator - N1CALL - 20260827 2005L');
  assert.equal(m.attachments[0].name, 'RMS_Express_Form_Form-309_Viewer.xml');
  assert.ok(m.body.includes('FROM: N0CALL #1\nTO: N2CALL #7\nSUBJECT:\n Net check-in'));
  assert.match(m.attachments[0].content, /<opper>2026-08-27 0800 – 2026-08-27 2000<\/opper>/);
  assert.match(m.attachments[0].content, /<senders_callsign>N1CALL<\/senders_callsign>/);
  const r = R.importIcs309(m.attachments[0].content);
  assert.equal(r.ok, true);
  for (const id of Object.keys(v)) assert.equal(r.plan[id], id === 'f-op-call' ? 'N1CALL' : v[id], id);
  assert.deepStrictEqual(r.plan.rows, rows);
  assert.equal(F.ics309Message({}, [{}], ST, NOW), null);
});

test('ICS-205: XML only, the body, and the plan round trips through both', () => {
  const v = { 'f-inc': 'County Exercise', 'f-dp': '2026-08-27', 'f-tp': '1430L',
    'f-df': '2026-08-27', 'f-dt': '2026-08-28', 'f-tf': '0800L', 'f-tt': '2000L',
    'f-special': 'Monitor CMD-1', 'f-pn': 'A. Operator', 'f-pd': '20260827 1300L', 'f-pg': '1' };
  const channels = [
    { zone: 'Z1', ch: '1', func: 'Command', name: 'CMD-1', assignment: 'Command', rxfreq: '146.5200 W',
      rxtone: '100.0', txfreq: '146.5200 W', txtone: '100.0', mode: 'A', remarks: 'simplex' },
    { zone: 'Z1', ch: '2', func: 'Tactical', name: 'TAC-1', assignment: 'Group', rxfreq: '147.1000 n',
      rxtone: '', txfreq: '147.7000 N', txtone: '103.5', mode: 'A', remarks: '' },
  ];
  const m = F.ics205Message(v, channels, ST, NOW);
  assert.equal(m.subject, 'ICS 205 - County Exercise - 2026-08-27 1430L');
  assert.equal(m.attachments.length, 1);
  assert.equal(m.attachments[0].name, 'RMS_Express_Form_ICS205 Radio Plan_Viewer.xml');
  const xmlText = m.attachments[0].content;
  assert.match(xmlText, /<rx1>146\.5200<\/rx1>\n    <nwmode1>W<\/nwmode1>/);
  assert.match(xmlText, /<zonegrp10><\/zonegrp10>/, 'ten channel slots at least, as Winlink writes');
  assert.match(xmlText, /<dateto>2026-08-28<\/dateto>\n    <timefrom>0800L<\/timefrom>/);
  const want = { ...v, channels: channels.map((c) => ({ ...c, rxfreq: c.rxfreq.toUpperCase() })) };
  for (const [source, text] of [['xml', xmlText], ['body', m.body]]) {
    const r = R.importIcs205(text);
    assert.equal(r.source, source);
    for (const id of Object.keys(v)) assert.equal(r.plan[id], v[id], `${source} ${id}`);
    assert.deepStrictEqual(r.plan.channels, want.channels, source);
  }
  assert.equal(F.ics205Message({}, [{ zone: 'Z1' }], ST, NOW), null);
});

test('the escaping keeps markup in a field from breaking the document', () => {
  const m = F.ics213Message(V213, ST, NOW);
  assert.match(m.attachments[0].content, /<message>Need 40 gal diesel by 1800 &amp; a &lt;pump&gt;\.<\/message>/);
});

// ── the toolbar ─────────────────────────────────────────────────────────────

test('without the Winlink sender there is no send slot', () => {
  assert.deepStrictEqual(F.winlinkSlot(null, () => {}, 't'), {});
  const sender = { fromPage() {} };
  let got = null;
  const slots = F.winlinkSlot(sender, (s) => { got = s; }, 'Queue it');
  assert.deepStrictEqual(Object.keys(slots), ['winlink']);
  assert.equal(slots.winlink.title, 'Queue it');
  slots.winlink.onClick();
  assert.equal(got, sender);
});

test('each form page wires its send and its import, and no longer says they are missing', () => {
  for (const n of ['205', '213', '214', '309']) {
    const src = page(n);
    const name = n === '309' ? 'ics309' : `ics${n}`;
    assert.ok(src.includes(`${name}Message(`), `ics-${n} builds no Winlink message`);
    assert.ok(src.includes(`importIcs${n}`), `ics-${n} does not use the reader`);
    assert.ok(src.includes('...winlinkSlot(winlink'), `ics-${n} has no winlink slot`);
    assert.ok(src.includes('importForm: {'), `ics-${n} has no Import Winlink Form slot`);
    assert.ok(!src.includes('handoff:'), `ics-${n} still sends through handoff`);
    assert.ok(!src.includes('Neither is'), `ics-${n}'s top comment still says Winlink is missing`);
  }
});
