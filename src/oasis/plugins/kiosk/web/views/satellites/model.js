// SATELLITES in the display area, pure (view.js draws it).

/** Each satellite once, at its pass under way or its next within the horizon: MON the
 *  monitored ones, ALL every one with a pass. Overhead first, then by rise.
 *  [{norad, pass, up, mins, mon}] */
export function nextPasses(passes, monitored, view, now, horizonS = 24 * 3600) {
  const mon = new Set((monitored || []).map(Number));
  const out = [];
  Object.entries(passes || {}).forEach(([key, list]) => {
    const norad = Number(key);
    if (view === 'mon' && !mon.has(norad)) return;
    const p = (list || []).find((x) => x.los > now);
    if (!p || p.aos - now > horizonS) return;
    const up = p.aos <= now;
    out.push({ norad, pass: p, up, mins: up ? 0 : Math.ceil((p.aos - now) / 60), mon: mon.has(norad) });
  });
  return out.sort((a, b) => (b.up - a.up) || a.pass.aos - b.pass.aos);
}

/** A countdown short enough for a card: "44m", "2h05". */
export const until = (mins) => (mins < 60 ? `${mins}m` : `${Math.floor(mins / 60)}h${String(mins % 60).padStart(2, '0')}`);

/** A satellite as operators say it: its name without the orbit tag ([LEO]), then
 *  its amateur designator: "ASRTU-1 [AO-123]". */
export function label(sat) {
  const base = String(sat.name || '').replace(/\s*\[[^\]]*\]\s*$/, '').trim() || `#${sat.norad}`;
  return sat.designator ? `${base} [${sat.designator}]` : base;
}

/** A card tapped in ALL: its monitoring turned on or off (MON's tap chooses the pass shown instead). */
export function tapped(monitored, norad) {
  const mon = (monitored || []).map(Number);
  return mon.includes(norad) ? mon.filter((n) => n !== norad) : [...mon, norad];
}

export const SOON_S = 600;               // AOS within 10 minutes: pointing, not planning

/** What a pass asks of the right column: 'up' and 'soon' point, 'later' plans. */
export const phaseOf = (pass, now) => (pass.aos <= now ? 'up' : pass.aos - now <= SOON_S ? 'soon' : 'later');

/** The pass the right column shows: the chosen satellite's while it is chosen, else MON's first. */
export const focusOf = (mon, chosen) => (chosen != null && mon.find((x) => x.norad === chosen)) || mon[0] || null;

/** A point of the sky on a disc of radius r: the horizon the rim, the zenith the centre, north up. */
export function skyXY(az, el, r) {
  const d = (r * (90 - Math.max(0, el))) / 90;
  const a = (az * Math.PI) / 180;
  return [d * Math.sin(a), -d * Math.cos(a)];
}

/** Where a pass's sky path ([[t, az, el]], the predictor's) puts the satellite at now, or null outside it. */
export function posAt(path, now) {
  if (!path || path.length < 2 || now < path[0][0] || now > path[path.length - 1][0]) return null;
  const i = Math.max(1, path.findIndex((p) => p[0] >= now));
  const [t0, a0, e0] = path[i - 1];
  const [t1, a1, e1] = path[i];
  const f = t1 > t0 ? (now - t0) / (t1 - t0) : 0;
  const da = ((a1 - a0 + 540) % 360) - 180;         // the short way round through north
  return [(a0 + da * f + 360) % 360, e0 + (e1 - e0) * f];
}

/** The timeline: each satellite's passes inside [now, now + windowS], as fractions of it. */
export function bars(passes, norads, now, windowS) {
  return norads.map((norad) => ({
    norad,
    items: ((passes || {})[norad] || []).filter((p) => p.los > now && p.aos < now + windowS)
      .map((p) => ({ x0: Math.max(0, (p.aos - now) / windowS), x1: Math.min(1, (p.los - now) / windowS), el: p.max_el })),
  }));
}

/** A countdown in minutes and seconds: "07:45"; past the hour, "1:07:45". */
export function mmss(sec) {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
  return `${h ? `${h}:` : ''}${m}:${String(s % 60).padStart(2, '0')}`;
}
