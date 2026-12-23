// The filters, a bar of labelled cells under the map's header (TRAFFIC's
// way): KIND as TRAFFIC's source pills, each kind in its colour with how
// many satellites of the roster it keeps, and BAND as blue segments (only
// with more than one band in the roster). Both additive: none chosen keeps
// every satellite, and choosing every one is the same as none. They act on
// the roster, the map, the timeline and the sky; kept per browser.

import { t } from '/js/texts.js';
import * as R from './roster-model.js';
import { h } from './format.js';

const KIND_TEXT = { crewed: 'satellites.map.kind.crewed', voice: 'satellites.map.kind.voice', linear: 'satellites.map.kind.linear',
  aprs: 'satellites.map.kind.aprs', sstv: 'satellites.map.kind.sstv', weather: 'satellites.map.kind.weather', data: 'satellites.map.kind.data' };
const BAND_TEXT = { '2m': 'satellites.map.band.2m', '70cm': 'satellites.map.band.70cm', '23cm': 'satellites.map.band.23cm',
  wx: 'satellites.map.band.wx' };

export function createFilters(el, { onChange }) {
  const kinds = el.querySelector('#sm-f-kinds');
  const bands = el.querySelector('#sm-f-bands');
  const bandCell = el.querySelector('#sm-f-band-cell');
  let sig = '';

  /** offered: R.present(roster). */
  function render(filters, offered) {
    const s = JSON.stringify([filters, offered]);
    if (s === sig) return;
    sig = s;
    const press = (key, v, shown) => onChange({ ...filters, [key]: R.toggle(filters[key], v, shown) });
    const kv = offered.kinds.map((x) => x.v);
    kinds.replaceChildren(...offered.kinds.map(({ v, n }) => {
      const b = h('button', `src-pill k-${v}${(filters.kinds || []).includes(v) ? ' active' : ''}`, `${t(KIND_TEXT[v])} ${n}`);
      b.type = 'button';
      b.title = t('satellites.map.filter.kind_tip');
      b.addEventListener('click', () => press('kinds', v, kv));
      return b;
    }));
    bandCell.hidden = offered.bands.length < 2;
    const bv = offered.bands.map((x) => x.v);
    bands.replaceChildren(...offered.bands.map(({ v }) => {
      const b = h('button', null, t(BAND_TEXT[v]));
      b.type = 'button';
      b.setAttribute('aria-pressed', String((filters.bands || []).includes(v)));
      b.addEventListener('click', () => press('bands', v, bv));
      return b;
    }));
  }

  return { render };
}
