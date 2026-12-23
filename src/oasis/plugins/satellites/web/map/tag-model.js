// The SATELLITES tag's rule, pure: a monitored satellite overhead, else one
// rising within SOON_S. passes: {norad: [{aos, los}]} (the predictor's).

export const SOON_S = 10 * 60;

/** {state: 'up' | 'soon', norad, aos, los} for the one to show, or null. Overhead
 *  first (the one setting last), then the next to rise. */
export function nextUp(passes, monitored, now) {
  let up = null;
  let soon = null;
  for (const norad of monitored) {
    for (const p of passes[norad] || []) {
      if (p.aos <= now && now < p.los) {
        if (!up || p.los > up.los) up = { state: 'up', norad, aos: p.aos, los: p.los };
      } else if (p.aos > now && p.aos - now <= SOON_S) {
        if (!soon || p.aos < soon.aos) soon = { state: 'soon', norad, aos: p.aos, los: p.los };
      }
    }
  }
  return up || soon;
}
