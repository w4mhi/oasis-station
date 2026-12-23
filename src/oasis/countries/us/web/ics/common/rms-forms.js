// The Winlink messages the four ICS forms send: a text body as Winlink renders
// the form, plus the RMS_Express_Form XML attachment that rms-form-import.js
// reads back. Pure: v is the form's fields by id, st the station
// ({ call, grid }), now the clock. Each *Message() returns the payload for
// /plugins/winlink/send.js's fromPage(), or null when there is nothing to send.
// The XML shapes follow real received forms; tags and template versions are
// Winlink's and must not change.

const pad2 = (n) => String(n).padStart(2, '0');
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const field = (v) => (id) => String(v[id] ?? '');
const both = (a, b) => [a, b].filter(Boolean).join(' ');

// Local time, YYYYMMDDHHMMSS (submission_datetime) and YYYYMMDDHHMM.
export function stamp14(n) {
  return stamp12(n) + pad2(n.getSeconds());
}
export function stamp12(n) {
  return n.getFullYear() + pad2(n.getMonth() + 1) + pad2(n.getDate()) + pad2(n.getHours()) + pad2(n.getMinutes());
}

const call = (st) => String(st?.call || '').toUpperCase();

function formParameters(st, now, version, display, reply = '') {
  return `  <form_parameters>
    <xml_file_version>1.0</xml_file_version>
    <rms_express_version>${version}</rms_express_version>
    <submission_datetime>${stamp14(now)}</submission_datetime>
    <senders_callsign>${esc(call(st))}</senders_callsign>
    <grid_square>${esc(st?.grid || '')}</grid_square>
    <display_form>${display}</display_form>
    <reply_template>${reply}</reply_template>
  </form_parameters>`;
}

// The message header variables of the 205/214/309 templates.
function msgVars(st, name) {
  return `    <msgto></msgto>
    <msgcc></msgcc>
    <msgsender>${esc(call(st))}</msgsender>
    <name>${esc(name)}</name>
    <msgsubject></msgsubject>
    <msgbody></msgbody>
    <msgp2p>False</msgp2p>
    <msgro>False</msgro>
    <msgpostoffice>False</msgpostoffice>
    <msgisreply>False</msgisreply>
    <msgisforward>False</msgisforward>
    <msgisacknowledgement>False</msgisacknowledgement>
    <msgseqnum>0</msgseqnum>`;
}

const xmlDoc = (params, vars) => `<?xml version="1.0"?>
<RMS_Express_Form>
${params}
  <variables>
${vars}
  </variables>
</RMS_Express_Form>`;

const xmlAttachment = (name, content) => ({ name, type: 'application/xml', content });

// ── ICS-213 ─────────────────────────────────────────────────────────────────
// Blocks 9-10 exist only once someone has replied.
export function ics213HasReply(v) {
  const g = field(v);
  return ['f-reply', 'f-rep-name', 'f-rep-pos', 'f-rep-sig', 'f-rep-dt'].some((id) => g(id).trim() !== '');
}

// Blocks 9-10 follow Winlink's ICS213_SendReply.0 template.
export function ics213Body(v) {
  const g = field(v);
  const lines = [
    'GENERAL MESSAGE (ICS 213)',
    `1. Incident Name: ${g('f-inc')}`,
    `2. To (Name and Position): ${g('f-to')}`,
    `3. From (Name and Position): ${g('f-from')}`,
    `4. Subject: ${g('f-subj')}`,
    `5. Date: ${g('f-date')}`,
    `6. Time: ${g('f-time')}`,
    '7. Message:',
    '',
    g('f-msg'),
    '',
    `8. Approved by: ${g('f-appr-name')}`,
    `8a. Position/Title: ${g('f-appr-pos')}`,
  ];
  if (ics213HasReply(v)) {
    lines.push('', '9. Reply:', '', g('f-reply'), '',
      `10. Replied by: ${g('f-rep-name')}`,
      `    Position / Title: ${g('f-rep-pos')}`,
      `    Date / Time: ${g('f-rep-dt')}`);
    // The template has no variable for the signature: the body is its only way.
    if (g('f-rep-sig').trim()) lines.push(`    Signature: ${g('f-rep-sig')}`);
  }
  return lines.join('\n');
}

export function ics213Xml(v, st, now = new Date()) {
  const g = field(v);
  const reply = ics213HasReply(v);
  const E = (id) => esc(g(id));
  const params = formParameters(st, now, '1.8.2.0',
    reply ? 'ICS213_SendReply_Viewer.html' : 'ICS213_Initial_Viewer.html', 'ICS213_SendReply.0');
  return xmlDoc(params, `    <msgsender>${esc(call(st))}</msgsender>
    <msgp2p>False</msgp2p>
    <msgisreply>${reply ? 'True' : 'False'}</msgisreply>
    <msgisforward>False</msgisforward>
    <msgisacknowledgement>False</msgisacknowledgement>
    <exbtn>true</exbtn>
    <isexercise></isexercise>
    <formtitle></formtitle>
    <inc_name>${E('f-inc')}</inc_name>
    <to_name>${E('f-to')}</to_name>
    <fm_name>${E('f-from')}</fm_name>
    <subjectline>${E('f-subj')}</subjectline>
    <mdate>${E('f-date')}</mdate>
    <mtime>${E('f-time')}</mtime>
    <timestamp>${stamp12(now)}</timestamp>
    <timestamp2>${now.toISOString()}</timestamp2>
    <mapfilename>ICS-213</mapfilename>
    <message>${E('f-msg')}</message>
    <message2>${E('f-msg')}</message2>
    <approved_name>${E('f-appr-name')}</approved_name>
    <approved_postitle>${E('f-appr-pos')}</approved_postitle>
    <reply>${E('f-reply')}</reply>
    <rply_by>${E('f-rep-name')}</rply_by>
    <rply_position>${E('f-rep-pos')}</rply_position>
    <rply_dtm>${E('f-rep-dt')}</rply_dtm>
    <templateversion>ICS 213  v.43.8</templateversion>`);
}

export function ics213Message(v, st, now = new Date()) {
  const g = field(v);
  if (!g('f-subj').trim() && !g('f-msg').trim()) return null;
  const name = ics213HasReply(v)
    ? 'RMS_Express_Form_ICS213_SendReply_Viewer.xml' : 'RMS_Express_Form_ICS213_Initial_Viewer.xml';
  return {
    to: '',
    subject: `ICS-213: ${g('f-subj') || '(no subject)'}${g('f-date') ? ` - ${g('f-date')}` : ''}${g('f-time') ? ` ${g('f-time')}` : ''}`,
    body: ics213Body(v),
    note: 'ICS-213 form — enter the recipient callsign, then Queue.',
    attachments: [xmlAttachment(name, ics213Xml(v, st, now))],
  };
}

// ── ICS-214 ─────────────────────────────────────────────────────────────────
const from214 = (g) => both(g('f-df'), g('f-tf'));
const to214 = (g) => both(g('f-dt'), g('f-tt'));

export function ics214Body(v, res, act, st) {
  const g = field(v);
  const out = [
    'ICS214', 'PAGE # 1', '',
    `1. Incident or Event Name:\t${g('f-inc')}`,
    '2. Operational Period:',
    ` From:\t${from214(g)}`,
    ` To:\t${to214(g)}`,
    '',
    `3: Name:\t${g('f-name')}`,
    `4: ICS Position:\t${g('f-pos')}`,
    `5  Home Agency & Unit:\t${g('f-agency')}`,
    '----------------------------------------------',
    '6. RESOURCES ASSIGNED:', '',
    ['NAME', 'ICS POSITION', 'HOME AGENCY'].join('\t'),
  ];
  res.forEach((r) => out.push([r.name, r.pos, r.agency].join('\t')));
  out.push('----------------------------------------------', '7. ACTIVITY LOG OF NOTABLE EVENTS:', '',
    ['DATE & TIME', 'ACTIVITY'].join('\t'));
  act.forEach((a) => out.push([a.dt, a.act].join('\t')));
  out.push('---------------------------------------------',
    `4. PREPARED BY:\t${g('f-pn')}`,
    '---------------------------------------------', '',
    `Express Sending Station:\t${call(st)}`,
    'Senders Template Version:\tICS 214 v 17.10',
    '[No changes or editing of this message are allowed]');
  return out.join('\n');
}

export function ics214Xml(v, res, act, st, now = new Date()) {
  const g = field(v);
  const E = (id) => esc(g(id));
  let rows = '';
  for (let i = 1; i <= Math.max(8, res.length); i++) {
    const r = res[i - 1] || {};
    rows += `    <name${i}>${esc(r.name || '')}</name${i}>\n`
      + `    <ics_position${i}>${esc(r.pos || '')}</ics_position${i}>\n`
      + `    <home_agency${i}>${esc(r.agency || '')}</home_agency${i}>\n`;
  }
  for (let i = 1; i <= Math.max(24, act.length); i++) {
    const a = act[i - 1] || {};
    rows += `    <activitydatetime${i}>${esc(a.dt || '')}</activitydatetime${i}>\n`
      + `    <activities${i}>${esc(a.act || '')}</activities${i}>\n`;
  }
  return xmlDoc(formParameters(st, now, '1.8.2.2', 'ICS214_Viewer.html'), `${msgVars(st, g('f-name'))}
    <parseme2></parseme2>
    <incident_name>${E('f-inc')}</incident_name>
    <page>1</page>
    <formtitle></formtitle>
    <datetimefrom>${esc(from214(g))}</datetimefrom>
    <datetimeto>${esc(to214(g))}</datetimeto>
    <ics_position>${E('f-pos')}</ics_position>
    <parseme></parseme>
    <home_agency>${E('f-agency')}</home_agency>
${rows}    <preparedname>${E('f-pn')}</preparedname>
    <submit>Submit</submit>
    <testcall>${esc(call(st))}</testcall>
    <templateversion>ICS 214 v 17.10</templateversion>`);
}

export function ics214Message(v, resAll, actAll, st, now = new Date()) {
  const g = field(v);
  const res = resAll.filter((r) => r.name || r.pos || r.agency);
  const act = actAll.filter((a) => a.dt || a.act);
  if (!res.length && !act.length && !g('f-inc').trim()) return null;
  return {
    to: '',
    subject: `ICS 214 - ${g('f-inc') || 'Activity Log'}${g('f-name') ? ` - ${g('f-name')}` : ''}${from214(g) ? ` - ${from214(g)}` : ''}`,
    body: ics214Body(v, resAll, actAll, st),
    note: 'ICS-214 log — enter the recipient callsign, then Queue.',
    attachments: [xmlAttachment('RMS_Express_Form_ICS214_Viewer.xml', ics214Xml(v, resAll, actAll, st, now))],
  };
}

// ── ICS-309 ─────────────────────────────────────────────────────────────────
// Winlink's Form 309 rows have no message number, so it rides on the callsign
// ("N0CALL #12"); the Message column is the Subject.
const call309 = (g, st) => (g('f-op-call') || st?.call || '').toUpperCase();
const station309 = (cs, mn) => (cs || '') + (mn ? ` #${mn}` : '');

export function opPeriod309(v) {
  const g = field(v);
  return [both(g('f-df'), g('f-tf')), both(g('f-dt'), g('f-tt'))].filter(Boolean).join(' – ');
}

export function ics309Body(v, rows, st) {
  const g = field(v);
  const cs = call309(g, st);
  const out = [
    ' - Form 309', '',
    'PAGE #: 1', '',
    'Task#: ',
    `Task Name: ${g('f-net')}`, '',
    `Date/Time Prepared: ${g('f-prep-dt')}`,
    `Operational Period #: ${opPeriod309(v)}`, '',
    `Radio Operator Name: ${g('f-op-name')}`,
    `Station ID: ${cs}`,
    `Express Sender: ${cs}`, '',
    '         LOG',
    '----------------------------',
  ];
  rows.forEach((r) => {
    out.push(`TIME: ${r.time || ''}`, 'STATION ID:', `FROM: ${station309(r.fcs, r.fmn)}`,
      `TO: ${station309(r.tcs, r.tmn)}`, 'SUBJECT:', ` ${r.msg || ''}`, '');
  });
  out.push('------------------',
    `Express Sending Station: ${cs}`,
    'Senders Template Version: Form 309 v13.12',
    '[No changes or editing of this message are allowed]');
  return out.join('\n');
}

export function ics309Xml(v, rows, st, now = new Date()) {
  const g = field(v);
  const cs = call309(g, st);
  let rowXml = '';
  for (let i = 1; i <= Math.max(30, rows.length); i++) {
    const r = rows[i - 1] || {};
    rowXml += `    <time${i}>${esc(r.time || '')}</time${i}>\n`
      + `    <from${i}>${esc(station309(r.fcs, r.fmn))}</from${i}>\n`
      + `    <to${i}>${esc(station309(r.tcs, r.tmn))}</to${i}>\n`
      + `    <sub${i}>${esc(r.msg || '')}</sub${i}>\n`;
  }
  return xmlDoc(formParameters({ ...st, call: cs }, now, '1.8.2.2', 'Form-309_Viewer.html'),
    `${msgVars({ call: cs }, g('f-op-name'))}
    <parseme2></parseme2>
    <task></task>
    <activitydatetime1>${esc(g('f-prep-dt'))}</activitydatetime1>
    <opper>${esc(opPeriod309(v))}</opper>
    <title>${esc(g('f-inc'))}</title>
    <taskname>${esc(g('f-net'))}</taskname>
    <opname>${esc(g('f-op-name'))}</opname>
    <operid>${esc(cs)}</operid>
    <page>1</page>
    <parseme></parseme>
${rowXml}    <submit>Submit</submit>
    <testcall>${esc(cs)}</testcall>
    <templateversion>Form 309 v13.12</templateversion>`);
}

export function ics309Message(v, rowsAll, st, now = new Date()) {
  const g = field(v);
  const rows = rowsAll.filter((r) => r.time || r.msg || r.fcs || r.tcs);
  if (!rows.length && !g('f-net').trim()) return null;
  const cs = call309(g, st);
  return {
    to: '',
    subject: `Form 309 - ${g('f-net') || 'Communications Log'}`
      + `${g('f-op-name') ? ` - ${g('f-op-name')}` : ''}${cs ? ` - ${cs}` : ''}`
      + `${g('f-prep-dt') ? ` - ${g('f-prep-dt')}` : ''}`,
    body: ics309Body(v, rowsAll, st),
    note: 'ICS-309 log — enter the recipient callsign, then Queue.',
    attachments: [xmlAttachment('RMS_Express_Form_Form-309_Viewer.xml', ics309Xml(v, rowsAll, st, now))],
  };
}

// ── ICS-205 ─────────────────────────────────────────────────────────────────
// The form's "146.5200 N" cell is Winlink's separate frequency and N/W columns.
export function splitFreq(s) {
  const p = String(s || '').trim().split(/\s+/);
  return { freq: p[0] || '', nw: (p[1] || '').toUpperCase() };
}

const CH_HEAD = ['ZONE GRP:', 'CH#:', 'FUNCTION:', 'CH NAME:', 'ASSIGNMENT:', 'RX FREQ:', 'N or W:',
  'RX TONE:', 'TX FREQ:', 'N or W:', 'TX TONE:', 'MODE:', 'REMARKS:'];

export function ics205Body(v, chans, st) {
  const g = field(v);
  const out = [
    `1. Incident Name:\t${g('f-inc')}`,
    `2. Date & Time Prepared:\t${both(g('f-dp'), g('f-tp'))}`,
    '',
    '3. Operational Period:',
    `From:\t${g('f-df')}\t${g('f-tf')}`,
    `To:\t${g('f-dt')}\t${g('f-tt')}`,
    '',
    '4. BASIC RADIO CHANNEL USE:',
    '',
    CH_HEAD.join('\t'),
  ];
  chans.forEach((c) => {
    const rx = splitFreq(c.rxfreq);
    const tx = splitFreq(c.txfreq);
    out.push([c.zone, c.ch, c.func, c.name, c.assignment, rx.freq, rx.nw, c.rxtone,
      tx.freq, tx.nw, c.txtone, c.mode, c.remarks].join('\t'));
  });
  out.push('', '--------------------------------------', '5. Special Instructions:', '', ` ${g('f-special')}`,
    '', '--------------------------------------',
    `6. Approved by:\t${g('f-pn')}\tDate/Time:\t${g('f-pd')}`,
    `IAP Page:\t${g('f-pg')}`,
    '', `Express Sender:\t${call(st)}`,
    '', '-------------------', 'Senders Template Version:\tICS205- v 19.5',
    '[No changes or editing of this message are allowed]');
  return out.join('\n');
}

export function ics205Xml(v, chans, st, now = new Date()) {
  const g = field(v);
  const E = (id) => esc(g(id));
  let chXml = '';
  for (let i = 1; i <= Math.max(10, chans.length); i++) {
    const c = chans[i - 1] || {};
    const rx = splitFreq(c.rxfreq);
    const tx = splitFreq(c.txfreq);
    const cells = [['zonegrp', c.zone], ['ch', c.ch], ['function', c.func], ['channelname', c.name],
      ['assignment', c.assignment], ['rx', rx.freq], ['nwmode', rx.nw], ['rxtone', c.rxtone],
      ['tx', tx.freq], ['tnwmode', tx.nw], ['txtone', c.txtone], ['mode', c.mode], ['remarks', c.remarks]];
    chXml += cells.map(([tag, val]) => `    <${tag}${i}>${esc(val || '')}</${tag}${i}>\n`).join('');
  }
  return xmlDoc(formParameters(st, now, '1.8.2.2', 'ICS205 Radio Plan_Viewer.html'), `${msgVars(st, g('f-pn'))}
    <parseme></parseme>
    <incident_name>${E('f-inc')}</incident_name>
    <formtitle></formtitle>
    <activitydatetime2>${esc(both(g('f-dp'), g('f-tp')))}</activitydatetime2>
    <datefrom>${E('f-df')}</datefrom>
    <dateto>${E('f-dt')}</dateto>
    <timefrom>${E('f-tf')}</timefrom>
    <timeto>${E('f-tt')}</timeto>
${chXml}    <specialinstructions>${E('f-special')}</specialinstructions>
    <preparedname>${E('f-pn')}</preparedname>
    <activitydatetime1>${E('f-pd')}</activitydatetime1>
    <iap_page>${E('f-pg')}</iap_page>
    <addattachment>attach</addattachment>
    <doattach>attach</doattach>
    <submit>Submit</submit>
    <testcall>${esc(call(st))}</testcall>
    <templateversion>ICS205- v 19.5</templateversion>`);
}

// The XML alone: it carries the whole plan. A PDF is sent by hand from Save PDF.
export function ics205Message(v, chansAll, st, now = new Date()) {
  const g = field(v);
  const chans = chansAll.filter((c) => c.ch || c.name || c.func || c.rxfreq || c.txfreq);
  if (!chans.length && !g('f-inc').trim()) return null;
  return {
    to: '',
    subject: `ICS 205 - ${g('f-inc') || 'Radio Communications Plan'}${g('f-dp') ? ` - ${both(g('f-dp'), g('f-tp'))}` : ''}`,
    body: ics205Body(v, chansAll, st),
    note: 'ICS-205 plan — enter the recipient callsign, then Queue.',
    attachments: [xmlAttachment('RMS_Express_Form_ICS205 Radio Plan_Viewer.xml', ics205Xml(v, chansAll, st, now))],
  };
}

// The toolbar's send slot exists only when the Winlink sender loaded.
export function winlinkSlot(sender, onSend, title) {
  return sender ? { winlink: { onClick: () => onSend(sender), title } } : {};
}
