// The clocks' colours, chosen per browser on the dashboard's TIME card (a
// click cycles one) and worn by every other clock on the station's pages,
// which never change them. The classes are css/common.css's clk-c-*.

export const COLOURS = ['blue', 'white', 'amber', 'green', 'chartreuse', 'orange'];
export const KEYS = { local: 'oasis.clock.loc.color', utc: 'oasis.clock.utc.color' };
const DEFAULT = 'white';

/** The colour chosen for a clock ('local' or 'utc') in this browser. */
export function stored(which) {
  try {
    const c = window.localStorage.getItem(KEYS[which]);
    return COLOURS.includes(c) ? c : DEFAULT;
  } catch (_) {
    return DEFAULT;
  }
}

export function wear(el, colour) {
  for (const c of COLOURS) el.classList.remove(`clk-c-${c}`);
  el.classList.add(`clk-c-${colour}`);
}

/** Keep el in a clock's colour, following a change made on another page. */
export function follow(el, which) {
  wear(el, stored(which));
  window.addEventListener('storage', (ev) => { if (ev.key === KEYS[which]) wear(el, stored(which)); });
}
