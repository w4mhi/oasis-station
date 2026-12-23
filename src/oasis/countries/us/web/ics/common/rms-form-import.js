// Read a Winlink RMS_Express_Form XML attachment back into the ICS form that
// emits it. A scanner for that flat, machine-written shape, not a general XML
// parser (no namespaces, attributes or nesting below <variables>): no DOM, so
// node --test covers it. Nothing here throws; the input is any file at all.

const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", '#39': "'" };

export function decodeEntities(s) {
  return String(s == null ? '' : s)
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, '$1')
    .replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCharCode(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCharCode(parseInt(d, 10)))
    .replace(/&([a-zA-Z]+|#\d+);/g, (m, name) => (Object.hasOwn(ENTITIES, name) ? ENTITIES[name] : m));
}

// Every <tag>value</tag> in a section; a repeated name keeps the last value.
function scanTags(section) {
  const out = {};
  const re = /<([A-Za-z_][\w.-]*)>([\s\S]*?)<\/\1>/g;
  let m;
  while ((m = re.exec(section))) out[m[1]] = decodeEntities(m[2]).trim();
  return out;
}

function slice(xml, tag) {
  const open = xml.indexOf(`<${tag}>`);
  const close = xml.indexOf(`</${tag}>`);
  if (open < 0 || close < 0 || close < open) return '';
  return xml.slice(open + tag.length + 2, close);
}

// -> { ok, error, params, vars, displayForm, replyTemplate, templateVersion, senderCall }
export function parseRmsForm(xmlText) {
  const text = String(xmlText || '');
  if (text.indexOf('<RMS_Express_Form') < 0) {
    return { ok: false, error: 'not an RMS_Express_Form document', vars: {}, params: {} };
  }
  const params = scanTags(slice(text, 'form_parameters'));
  const vars = scanTags(slice(text, 'variables'));
  if (!Object.keys(vars).length) return { ok: false, error: 'no <variables> section', vars: {}, params };
  return {
    ok: true,
    error: null,
    params,
    vars,
    displayForm: params.display_form || '',
    replyTemplate: params.reply_template || '',
    templateVersion: vars.templateversion || '',
    senderCall: params.senders_callsign || vars.msgsender || '',
  };
}

const named = (parsed, ...words) => {
  const hay = `${parsed.displayForm} ${parsed.templateVersion}`.toLowerCase();
  return words.some((w) => hay.includes(w));
};

// "2026-08-27 14:30" -> ['2026-08-27', '14:30']; a bare date keeps its time empty.
export function splitDateTime(s) {
  const t = String(s || '').trim();
  const i = t.indexOf(' ');
  return i < 0 ? [t, ''] : [t.slice(0, i), t.slice(i + 1).trim()];
}

// Winlink splits a frequency from its N/W marker; the form keeps them in one cell.
const join = (a, b) => [a, b].filter(Boolean).join(' ').trim();

// ── ICS-205 ─────────────────────────────────────────────────────────────────
export function isIcs205(parsed) {
  if (!parsed || !parsed.ok) return false;
  if (named(parsed, 'ics205', 'ics 205')) return true;
  return !!(parsed.vars.ch1 || parsed.vars.channelname1 || parsed.vars.rx1);
}

// RMS variables -> the plan applyPlan() takes ({ 'f-*': value, channels }).
export function toIcs205Plan(vars) {
  const v = vars || {};
  const g = (k) => v[k] || '';
  const [dp, tp] = splitDateTime(g('activitydatetime2'));
  const plan = {
    'f-inc': g('incident_name'),
    'f-dp': dp, 'f-tp': tp,
    'f-df': g('datefrom'), 'f-dt': g('dateto'),
    'f-tf': g('timefrom'), 'f-tt': g('timeto'),
    'f-special': g('specialinstructions'),
    'f-pn': g('preparedname'), 'f-pd': g('activitydatetime1'),
    'f-pg': g('iap_page'),
    channels: [],
  };
  for (let i = 1; i <= 60; i++) {
    if (!(`ch${i}` in v) && !(`channelname${i}` in v) && !(`rx${i}` in v)) break;   // rows are contiguous
    const c = {
      zone: g(`zonegrp${i}`), ch: g(`ch${i}`), func: g(`function${i}`),
      name: g(`channelname${i}`), assignment: g(`assignment${i}`),
      rxfreq: join(g(`rx${i}`), g(`nwmode${i}`)), rxtone: g(`rxtone${i}`),
      txfreq: join(g(`tx${i}`), g(`tnwmode${i}`)), txtone: g(`txtone${i}`),
      mode: g(`mode${i}`), remarks: g(`remarks${i}`),
    };
    if (Object.values(c).some(Boolean)) plan.channels.push(c);
  }
  return plan;
}

// The tab-delimited body sent beside the XML, for a message forwarded without
// its attachment. Best effort; the XML is preferred whenever it is there.
export function parseIcs205Body(body) {
  if (!body) return null;
  const lines = String(body).replace(/\r\n?/g, '\n').split('\n');
  const plan = { channels: [] };
  const cell = (t, i) => (t[i] || '').trim();
  let inTable = false;
  for (let i = 0; i < lines.length; i++) {
    const t = lines[i].split('\t');
    const key = cell(t, 0);
    if (/^1\.\s*Incident Name:/i.test(key)) plan['f-inc'] = cell(t, 1);
    else if (/Date & Time Prepared:/i.test(key)) [plan['f-dp'], plan['f-tp']] = splitDateTime(cell(t, 1));
    else if (/^From:/i.test(key)) { plan['f-df'] = cell(t, 1); plan['f-tf'] = cell(t, 2); }
    else if (/^To:/i.test(key)) { plan['f-dt'] = cell(t, 1); plan['f-tt'] = cell(t, 2); }
    else if (/^IAP Page:/i.test(key)) plan['f-pg'] = cell(t, 1);
    else if (/^6\.\s*Approved by:/i.test(key)) {
      plan['f-pn'] = cell(t, 1);
      const di = t.indexOf('Date/Time:');
      if (di >= 0) plan['f-pd'] = cell(t, di + 1);
    } else if (/^5\.\s*Special Instructions:/i.test(key)) {
      let j = i + 1;
      while (j < lines.length && !lines[j].trim()) j++;
      if (j < lines.length && !/^-+$/.test(lines[j].trim())) plan['f-special'] = lines[j].trim();
    } else if (key === 'ZONE GRP:') inTable = true;
    else if (inTable) {
      if (t.length >= 6 && (cell(t, 0) || cell(t, 1) || cell(t, 3) || cell(t, 5))) {
        plan.channels.push({
          zone: cell(t, 0), ch: cell(t, 1), func: cell(t, 2), name: cell(t, 3), assignment: cell(t, 4),
          rxfreq: join(cell(t, 5), cell(t, 6)), rxtone: cell(t, 7),
          txfreq: join(cell(t, 8), cell(t, 9)), txtone: cell(t, 10),
          mode: cell(t, 11), remarks: cell(t, 12),
        });
      } else inTable = false;
    }
  }
  return plan;
}

// Text in, { ok, plan, source: 'xml'|'body', sender } or { ok: false, error } out.
export function importIcs205(text) {
  const parsed = parseRmsForm(text);
  if (parsed.ok) {
    if (!isIcs205(parsed)) {
      return { ok: false, error: `that form is ${parsed.displayForm || 'another Winlink template'}, not an ICS-205` };
    }
    return { ok: true, plan: toIcs205Plan(parsed.vars), source: 'xml', sender: parsed.senderCall };
  }
  const plan = parseIcs205Body(text);
  if (plan && (plan['f-inc'] || plan.channels.length)) return { ok: true, plan, source: 'body', sender: '' };
  return { ok: false, error: parsed.error || 'no ICS-205 content found in that file' };
}

// ── ICS-213 ─────────────────────────────────────────────────────────────────
export function isIcs213(parsed) {
  if (!parsed || !parsed.ok) return false;
  if (named(parsed, 'ics213', 'ics 213')) return true;
  return !!(parsed.vars.subjectline || parsed.vars.message);
}

// The reply block comes in too: a received ICS-213 carrying one is the round trip.
export function toIcs213Plan(vars) {
  const v = vars || {};
  const g = (k) => v[k] || '';
  return {
    'f-inc': g('inc_name'),
    'f-to': g('to_name'),
    'f-from': g('fm_name'),
    'f-subj': g('subjectline'),
    'f-date': g('mdate'),
    'f-time': g('mtime'),
    'f-msg': g('message') || g('message2'),
    'f-appr-name': g('approved_name'),
    'f-appr-pos': g('approved_postitle'),
    'f-reply': g('reply'),
    'f-rep-name': g('rply_by'),
    'f-rep-pos': g('rply_position'),
    'f-rep-dt': g('rply_dtm'),
  };
}

// ── ICS-214 ─────────────────────────────────────────────────────────────────
export function isIcs214(parsed) {
  if (!parsed || !parsed.ok) return false;
  if (named(parsed, 'ics214', 'ics 214')) return true;
  return !!(parsed.vars.activities1 || parsed.vars.activitydatetime1);
}

export function toIcs214Plan(vars) {
  const v = vars || {};
  const g = (k) => v[k] || '';
  const [df, tf] = splitDateTime(g('datetimefrom'));
  const [dt, tt] = splitDateTime(g('datetimeto'));
  const plan = {
    'f-inc': g('incident_name'),
    'f-df': df, 'f-tf': tf, 'f-dt': dt, 'f-tt': tt,
    'f-name': g('name'),
    'f-pos': g('ics_position'),
    'f-agency': g('home_agency'),
    'f-pn': g('preparedname'),
    res: [], act: [],
  };
  for (let i = 1; i <= 60; i++) {
    if (!(`name${i}` in v) && !(`ics_position${i}` in v) && !(`home_agency${i}` in v)) break;
    const r = { name: g(`name${i}`), pos: g(`ics_position${i}`), agency: g(`home_agency${i}`) };
    if (r.name || r.pos || r.agency) plan.res.push(r);
  }
  for (let j = 1; j <= 200; j++) {
    if (!(`activities${j}` in v) && !(`activitydatetime${j}` in v)) break;
    const a = { dt: g(`activitydatetime${j}`), act: g(`activities${j}`) };
    if (a.dt || a.act) plan.act.push(a);
  }
  return plan;
}

// ── ICS-309 ─────────────────────────────────────────────────────────────────
export function isIcs309(parsed) {
  if (!parsed || !parsed.ok) return false;
  if (named(parsed, '309')) return true;
  return !!(parsed.vars.taskname || parsed.vars.sub1);
}

// "N0CALL #12" (callsign plus message number) -> the table's two fields.
export function splitStation(s) {
  const t = String(s || '').trim();
  const m = t.match(/^(.*?)\s*#(\S+)$/);
  return m ? { call: m[1].trim(), num: m[2] } : { call: t, num: '' };
}

// "from – to": the dash must have spaces around it, or an ISO date is torn apart.
export function splitOpPeriod(s) {
  const parts = String(s || '').split(/\s+[–—-]\s+/);
  const [df, tf] = splitDateTime(parts[0] || '');
  const [dt, tt] = splitDateTime(parts[1] || '');
  return { df, tf, dt, tt };
}

export function toIcs309Plan(vars) {
  const v = vars || {};
  const g = (k) => v[k] || '';
  const op = splitOpPeriod(g('opper'));
  const plan = {
    'f-inc': g('title'),
    'f-net': g('taskname'),
    'f-op-name': g('opname'),
    'f-op-call': g('operid'),
    'f-prep-dt': g('activitydatetime1'),
    'f-df': op.df, 'f-tf': op.tf, 'f-dt': op.dt, 'f-tt': op.tt,
    rows: [],
  };
  for (let i = 1; i <= 200; i++) {
    if (!(`time${i}` in v) && !(`sub${i}` in v) && !(`from${i}` in v)) break;
    const f = splitStation(g(`from${i}`));
    const t = splitStation(g(`to${i}`));
    const row = { time: g(`time${i}`), msg: g(`sub${i}`), fcs: f.call, fmn: f.num, tcs: t.call, tmn: t.num };
    if (row.time || row.msg || row.fcs || row.tcs) plan.rows.push(row);
  }
  return plan;
}

// One importer per form: a page knows which form it is, and importing the
// wrong one silently would be worse than refusing.
function importer(name, matches, mapper) {
  return (text) => {
    const parsed = parseRmsForm(text);
    if (!parsed.ok) return { ok: false, error: parsed.error || `no ${name} content in that file` };
    if (!matches(parsed)) {
      return { ok: false, error: `that form is ${parsed.displayForm || 'another Winlink template'}, not an ${name}` };
    }
    return { ok: true, plan: mapper(parsed.vars), source: 'xml', sender: parsed.senderCall };
  };
}

export const importIcs213 = importer('ICS-213', isIcs213, toIcs213Plan);
export const importIcs214 = importer('ICS-214', isIcs214, toIcs214Plan);
export const importIcs309 = importer('Form-309', isIcs309, toIcs309Plan);
