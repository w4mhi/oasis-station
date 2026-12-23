import { ready as textsReady, t } from '/js/texts.js';

// The page's text (placeholders, tooltips, status lines) before anything renders.
await textsReady();

const q = document.getElementById('q');
const mc = document.getElementById('match-count');

q.addEventListener('input', function() {
  const term = this.value.trim().toLowerCase();
  let total = 0, shown = 0;
  document.querySelectorAll('.tbl-wrap tbody tr').forEach(tr => {
    total++;
    if (!term || tr.textContent.toLowerCase().includes(term)) {
      tr.classList.remove('hidden');
      shown++;
    } else {
      tr.classList.add('hidden');
    }
  });
  // A region with nothing left shows neither its heading nor its table.
  document.querySelectorAll('.tbl-wrap').forEach((wrap) => {
    const empty = !wrap.querySelector('tbody tr:not(.hidden)');
    wrap.hidden = empty;
    const label = wrap.previousElementSibling;
    if (label && label.classList.contains('region-label')) label.hidden = empty;
  });
  mc.textContent = term ? t('quickref.itu.matches', { shown, total }) : '';
});
