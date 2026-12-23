// The band-plan index: one card per amateur band of the selected plan,
// grouped by frequency (EHF down to LF/MF), each opening band.html for it.
import { ready as textsReady, t } from '/js/texts.js';

await textsReady();
const BP = window.OasisBandPlan;
const V = window.OasisBandPlanView;
BP.text = t;
const ACCENT = { SHF: '#c77dff', UHF: '#4db8ff', VHF: 'var(--green)', HF: 'var(--amber)' };
ACCENT.EHF = ACCENT.SHF;
ACCENT['LF/MF'] = ACCENT.HF;
const ORDER = ['EHF', 'SHF', 'UHF', 'VHF', 'HF', 'LF/MF'];
const host = document.getElementById('groups');

try {
  const { plan } = await V.loadPlan();
  document.getElementById('lede').textContent = t('bandplan.lede', { plan: plan.name });
  const groups = {};
  BP.amateurBands(plan).forEach((b) => { (groups[BP.group(b.lo)] ||= []).push(b); });
  host.innerHTML = ORDER.filter((g) => groups[g]).map((g) => `<div class="group-label">${g}</div><div class="grid">`
    + groups[g].map((b) => {
      const note = [b.summary, BP.licenseBadge(plan, b.id)].filter(Boolean).join(' · ');
      return `<a class="card" href="band.html?band=${encodeURIComponent(b.id)}" style="--cardaccent:${ACCENT[g]}">`
        + `<div class="card-band">${V.eh(b.label)}</div>`
        + `<div class="card-range">${V.rangeText(b.lo, b.hi)} MHz</div>`
        + (note ? `<div class="card-note">${V.eh(note)}</div>` : '') + '</a>';
    }).join('') + '</div>').join('');
} catch (e) {
  V.showError(host, t('bandplan.load_failed', { error: e.message }));
}
