// A service as DIAG reads it out, in words: its name, each gate's answer, the
// sentence that says who holds it. DIAG's panel and SYSLOG's column both say it.
// devices: Map of id -> hardware.devices row.

import { deviceName } from '/js/event-words.js';
import { formatDate, has, t, serviceName } from '/js/texts.js';
import { firstDown, unitsUp } from './model.js';
import { ANSWER_TEXT, LEAD_TEXT, SAY_TEXT } from './words.js';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const bare = (unit) => unit.replace(/\.service$/, '');
export const day = (date) => formatDate(date, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });

/** A row's name: a hardware service, a plugin's own units by the plugin's title, a core unit by its own name. */
export function name(r) {
  if (r.core) return r.id;
  if (!r.base) return serviceName(r.id);
  return r.id === 'webssh' ? t('layout.service.webssh') : has(`${r.id}.title`) ? t(`${r.id}.title`) : r.id;
}

/** A gate's answer, in words. */
export function answer(r, g, devices) {
  if (g.gate === 'connected' && r.feeder) return `${deviceName(devices, r.feeder.device)} · ${r.feeder.port}`;
  if (g.gate === 'units' && g.answer !== 'off') return t('diag.units.up', unitsUp(r));
  if (g.gate === 'operator' && g.answer === 'no' && r.stopped) return day(new Date(r.stopped.at));
  if (g.gate === 'safety' && g.answer === 'no' && r.stopped) return day(new Date(r.stopped.at));
  return t(ANSWER_TEXT[g.answer]);
}

/** Who holds it and why, as markup: the lead in bold, then the sentence. */
export function say(r, devices) {
  const u = firstDown(r);
  const when = r.stopped ? day(new Date(r.stopped.at)) : '';
  const device = r.feeder ? deviceName(devices, r.feeder.device) : '';
  let text;
  if (r.verdict === 'down' && u) {
    text = u.missing ? t('diag.say.no_unit', { unit: bare(u.unit) }) : t('diag.say.down', { unit: bare(u.unit), state: u.active });
    if (!u.missing && u.result && u.result !== 'success') text += ` ${t('diag.say.exit', { result: u.result, status: u.status || '0' })}`;
    if (r.ladder && r.ladder.confirming) text += ` ${t('diag.say.confirming')}`;
  } else if (r.verdict === 'safety' && !r.stopped) text = t('diag.say.safety_holds');
  else text = t(SAY_TEXT[r.verdict], { when, device });
  return `<b>${esc(t(LEAD_TEXT[r.owner]))}</b> ${esc(text)}`;
}
