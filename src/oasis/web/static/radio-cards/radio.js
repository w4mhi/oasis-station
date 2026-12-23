// One radio's card: every operation and the exact keys that perform it.

import { ready as textsReady, t } from '/js/texts.js';
import { brandAccent, esc, isPresent, loadRows, METADATA_KEYS, radioColumn, subtitle } from './cards.js';

const radioName = new URLSearchParams(location.search).get('radio') || '';
const tbody = document.getElementById('tbody');
const message = (html) => { tbody.innerHTML = `<tr><td colspan="2" id="load-error">${html}</td></tr>`; };

function stepsCell(steps) {
  if (isPresent(steps)) return esc(steps);
  if (steps === '') return '<span class="na">—</span>';
  if (/^tbd$/i.test(steps)) return `<span class="tbd-text">${esc(steps)}</span>`;
  return `<span class="na-text">${esc(steps)}</span>`;
}

function render(rows) {
  if (!rows.length) { message(esc(t('radiocards.empty'))); return; }
  const headers = rows[0].map((h) => h.trim());
  const col = headers.indexOf(radioName);
  if (col === -1) {
    message(esc(t('radiocards.unknown_radio', { radio: radioName })));
    return;
  }
  const { meta, data } = radioColumn(rows, col);
  const title = document.getElementById('radio-title');
  document.title = t('files.root.title', { name: radioName });
  title.textContent = radioName;
  title.style.color = meta.Color || brandAccent(meta.Brand);
  const sub = subtitle(meta, data) || t('radiocards.card.subtitle');
  document.getElementById('radio-subtitle').textContent = sub;
  document.getElementById('rc-print-title').textContent = radioName;
  document.getElementById('rc-print-sub').textContent = sub;

  const html = [];
  for (const row of rows.slice(1)) {
    const op = (row[0] || '').trim();
    if (!op || METADATA_KEYS.includes(op)) continue;
    // A section row has an operation and a blank cell for every radio.
    if (headers.slice(1).every((_, i) => !(row[i + 1] || '').trim())) {
      html.push(`<tr class="row-section"><td colspan="2">${esc(op)}</td></tr>`);
      continue;
    }
    const steps = (row[col] || '').trim();
    html.push(`<tr${isPresent(steps) ? '' : ' class="empty-steps"'}>`
      + `<td class="op">${esc(op)}</td><td class="steps">${stepsCell(steps)}</td></tr>`);
  }
  tbody.innerHTML = html.join('');
}

// A standalone copy of the rendered card, for a laptop or a printout.
function savePage() {
  const blob = new Blob([`<!DOCTYPE html>\n${document.documentElement.outerHTML}`], { type: 'text/html' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${radioName.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}.html`;
  a.click();
  URL.revokeObjectURL(a.href);
}

document.getElementById('rc-print').addEventListener('click', () => window.print());
document.getElementById('rc-save').addEventListener('click', savePage);

textsReady().then(() => {
  if (!radioName) {
    document.getElementById('radio-title').textContent = t('radiocards.no_radio');
    message(`${esc(t('radiocards.no_radio_param'))} <a href="/static/radio-cards/">${esc(t('radiocards.back'))}</a>`);
  } else {
    loadRows().then(render).catch(() => message(esc(t('radiocards.load_failed'))));
  }
});
