// The radio-card index: one card per radio, grouped by make in CSV column order.

import { ready as textsReady, t } from '/js/texts.js';
import { brandAccent, esc, loadRows, radioColumn, subtitle } from './cards.js';

function render(rows) {
  if (!rows.length) return;
  const radios = rows[0].slice(1).map((h) => h.trim());
  const byBrand = new Map();
  radios.forEach((radio, i) => {
    const info = radioColumn(rows, i + 1);
    const brand = info.meta.Brand || t('radiocards.other_brand');
    if (!byBrand.has(brand)) byBrand.set(brand, []);
    byBrand.get(brand).push({ radio, ...info });
  });
  let html = '';
  for (const [brand, list] of byBrand) {
    html += `<div class="group-label" style="--cardaccent:${esc(brandAccent(brand))}">${esc(brand)}</div><div class="grid">`;
    for (const r of list) {
      const color = r.meta.Color || brandAccent(brand);
      html += `<a class="card" href="/static/radio-cards/radio.html?radio=${encodeURIComponent(r.radio)}" style="--cardaccent:${esc(color)}">`
        + `<div class="card-model">${esc(r.radio)}</div>`
        + `<div class="card-type">${esc(subtitle(r.meta, r.data))}</div></a>`;
    }
    html += '</div>';
  }
  document.getElementById('content').innerHTML = html;
}

textsReady().then(loadRows).then(render).catch(() => {
  document.getElementById('content').innerHTML = `<p id="content-error">${esc(t('radiocards.load_failed'))}</p>`;
});
