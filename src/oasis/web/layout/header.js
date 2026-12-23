// Compact dashboard. The guardian stays outside both views.
import { onStatus, subscribe } from '/js/events.js';
import { serviceName, t } from '/js/texts.js';
import { setFold } from '/js/fold.js';
import { face } from './battery-model.js';
import { STATE_CLASS, STATE_TEXT } from './core-model.js';
import { cpuFace } from './cpu-model.js';
import { levelOf } from './service-model.js';

const $ = id => document.getElementById(id);

export function faults(services, status, cards) {
  const issues = new Map();
  for (const svc of services) {
    if (!svc.installed) continue;
    const level = levelOf(svc);
    const missing = svc.feeder && svc.running !== false && svc.state === 'no_device';
    if (!missing && level !== 'down' && !['silent', 'paused', 'waiting'].includes(svc.state)) continue;
    const name = cards.find(c => c.service === svc.id)?.title || serviceName(svc.id);
    const word = t(`state.${svc.state}`, { service: svc.needs ? serviceName(svc.needs.service) : '' });
    issues.set(svc.id, { level: level || 'warn', text: `${name} ${word}` });
  }
  function add(id, name, state) {
    const level = STATE_CLASS[state];
    if (level !== 'down' && level !== 'warn') return;
    if (issues.has(id) && (level !== 'down' || issues.get(id).level === 'down')) return;
    issues.set(id, { level, text: `${name} ${t(STATE_TEXT[state])}` });
  }
  for (const [id, row] of Object.entries(status.core || {})) {
    add(row.service || id, t(`layout.core.${id}`), row.state);
  }
  for (const c of cards) {
    if (!c.service) add(c.id, c.title, status.services?.[c.id]?.state);
  }
  const { flag } = cpuFace(status.system);
  if (flag?.what) {
    issues.set('system', { level: flag.level === 'crit' ? 'down' : 'warn', text: t(flag.key, { what_text: flag.what }) });
  }
  return [...issues.values()].sort((a, b) => Number(b.level === 'down') - Number(a.level === 'down'));
}

function monitor(cards) {
  let services = [], status = {}, safety = null, battery = face(null);
  const alert = $('compact-alert');
  function paint() {
    const list = faults(services, status, cards);
    const mark = battery.mark;
    const volts = mark?.vars?.volts;
    $('compact-battery').textContent = volts ? t('layout.battery.volts', { volts }) : '';
    const key = battery.word || (mark?.amber ? mark.key : null);
    if (key) {
      const issue = { level: battery.card || 'warn', text: t(key) };
      if (issue.level === 'down' || list[0]?.level !== 'down') list.unshift(issue);
      else list.push(issue);
    }
    const clean = safety?.mode === 'idle' && !safety.warnings?.length;
    $('compact-health').textContent = clean && !list.length ? t('layout.compact.ok') : '';
    const first = list[0];
    alert.hidden = !first;
    alert.classList.toggle('cancel', first?.level === 'down');
    alert.classList.toggle('busy', first?.level !== 'down');
    alert.textContent = first ? first.text + (list.length > 1 ? ` +${list.length - 1}` : '') : '';
    alert.title = list.map(issue => issue.text).join('\n');
  }
  onStatus(state => {
    if (state === 'live') return;
    services = [];
    status = {};
    safety = null;
    battery = face(null);
    paint();
  });
  subscribe('hardware.services', e => { services = e.data || []; paint(); });
  subscribe('system.status', e => { status = e.data || {}; paint(); });
  subscribe('safety.status', e => { safety = e.data; paint(); });
  subscribe('safety.battery', e => { battery = face(e.data); paint(); });
}

export function start(doc, expanded = true) {
  const toggle = $('header-toggle');
  const speaker = $('clk-items');
  function setExpanded(expanded) {
    $('masthead').hidden = !expanded;
    $('compact').hidden = expanded;
    document.body.classList.toggle('compact-header', !expanded);
    $(expanded ? 'clk-card' : 'compact').append(speaker);
    setFold(toggle, expanded);
  }
  setExpanded(expanded);
  toggle.addEventListener('click', () => setExpanded($('masthead').hidden));
  $('compact-alert').addEventListener('click', () => { setExpanded(true); toggle.focus(); });
  if (!doc.portable) monitor(doc.service_cards);
}
