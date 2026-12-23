// What installing or removing a feature would do, from the feature graph
// (/api/setup/plan), shown before anything runs, and the run itself. Setup's
// feature list and STATION's INSTALL offers use the same box: what else it
// installs or removes, a choice between providers, or why it cannot.

import { lines, needsConfirm } from '/js/feature-plan-model.js';
import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

async function post(url, body) {
  const r = await fetch(url, { method: 'POST', headers: HEADERS, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

export const plan = (feature, selected, choices = {}) => post('/api/setup/plan', { feature, selected, choices });
export const run = (feature, selected, choices = {}) => post('/api/setup/features', { feature, selected, choices });

export { needsConfirm };

// Fill `box` with the plan; onPick(need, provider) re-plans with the pick.
export function render(box, p, { onPick, onConfirm, onCancel }) {
  const { self, out } = lines(p);
  box.innerHTML = out.map(([key, values]) => `<p>${esc(t(key, values))}</p>`).join('')
    + p.choose.map((c) => `<fieldset class="plan-pick" data-need="${esc(c.need)}">`
      + `<legend>${esc(t('setup.plan.choose', { feature: self }))}</legend>`
      + c.providers.map((f) => `<label><input type="radio" name="need-${esc(c.need)}" value="${esc(f.id)}"> ${esc(f.title)}</label>`).join('')
      + '</fieldset>').join('')
    + '<div class="plan-btns"></div>';
  box.querySelectorAll('.plan-pick').forEach((fs) => fs.addEventListener('change', (ev) => onPick(fs.dataset.need, ev.target.value)));
  const btns = box.querySelector('.plan-btns');
  const button = (key, cls, fn) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = `sbtn ${cls}`;
    b.textContent = t(key);
    b.addEventListener('click', fn);
    btns.append(b);
    return b;
  };
  if (!p.refused_by.length) button('setup.plan.confirm', 'ok', onConfirm).disabled = p.choose.length > 0;
  button('setup.plan.cancel', 'cancel', onCancel);
}
