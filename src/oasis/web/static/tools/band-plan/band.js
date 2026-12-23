// One band (?band=2m) or every amateur band of the selected plan: the bars,
// the legend and the lookup (old oasis's band.html and all-bands.html, which
// were the same view twice).
import { ready as textsReady, t } from '/js/texts.js';

await textsReady();
const BP = window.OasisBandPlan;
const V = window.OasisBandPlanView;
BP.text = t;
const host = document.getElementById('bands');
const id = new URLSearchParams(location.search).get('band');

try {
  const { plan } = await V.loadPlan();
  let bands = BP.amateurBands(plan);
  let only = null;
  if (id) {
    only = BP.band(plan, id);
    if (!only || only.kind !== 'amateur') throw new Error(t('bandplan.no_band', { plan: plan.name, band: id }));
    bands = [only];
    const name = only.title || only.label;
    document.title = t('bandplan.band_title', { band: name });
    document.getElementById('pg-title').textContent = t('bandplan.band_heading', { band: name });
    document.getElementById('bands-lbl').textContent = t('bandplan.band');
    const status = only.status ? t(only.status === 'secondary' ? 'bandplan.secondary' : 'bandplan.primary') : null;
    document.getElementById('pg-sub').textContent = [`${V.rangeText(only.lo, only.hi)} MHz`,
      BP.licenseBadge(plan, only.id), status, plan.name].filter(Boolean).join(' · ');
  } else {
    document.getElementById('pg-sub').textContent = t('bandplan.lede', { plan: plan.name });
  }
  host.innerHTML = '';
  bands.forEach((b) => host.appendChild(V.bandRow(plan, b)));
  V.attachTooltip(host, document.getElementById('tip'), plan);
  document.getElementById('leg').innerHTML = V.legend(plan, bands);
  V.wireLookup(plan, only, (bandId) => {
    document.querySelectorAll('.band-row').forEach((r) => r.classList.toggle('highlighted', r.dataset.band === bandId));
    const row = bandId && document.querySelector(`.band-row[data-band="${CSS.escape(bandId)}"]`);
    if (row && !only) row.scrollIntoView({ block: 'nearest' });
  });
} catch (e) {
  V.showError(host, id ? e.message : t('bandplan.load_failed', { error: e.message }));
}
