// The HARDWARE tile (the services hardware is assigned to), from what
// services.js holds: on the face how many have a device or reach out alone
// ("6 of 7"), a pip each, a device gone or else the first without one; the
// rows in the drawer. Its colour is its rows' only.

import { t } from '/js/texts.js';
import { cardState } from './state.js';
import { linkView } from './link.js';
import { assignRow, assignState, onRow, rowPick } from './service-model.js';

// The tile's rows (cards.js), in order, and the services behind each: APRS from
// the SDR feed or from a radio; Winlink with or without its gateway; CAT, every radio's.
export const ASSIGN = [['aprs', 'feed', 'aprs-kiss'], ['adsb'], ['winlink', 'winlink-gw'], ['satellites'], ['nwr'], ['receiver'], ['cat@*']];
const $ = (id) => document.getElementById(id);

// A service reaching out on its own, no radio (Winlink over telnet): its row says
// INTERNET while it is up on it (the service card's own word).
function alone(cards, find) {
  const out = new Map();
  cards.filter((c) => c.link).forEach((c) => {
    const v = linkView(c, find(c.service));
    if (v && v.sub && v.sub !== '—') out.set(c.service, t(v.sub));
  });
  return out;
}

// "12004094 +1": a long name shortened so the cell's ellipsis never eats the count.
function withMore(name, more) {
  if (!more) return name;
  return `${name.length > 16 ? `${name.slice(0, 15)}…` : name} +${more}`;
}

// ctx: {find(id) -> service, rows (devices), serialOf(feeder), services()}.
export function paintAssign(cards, ctx) {
  const card = $('side-card');
  if (!card) return;
  const names = card.querySelectorAll('.asg-svc'), devs = card.querySelectorAll('.asg-dev');
  const pips = $('asg-pips').children;
  const reach = alone(cards, ctx.find);
  const all = ctx.services() || [], presentOf = (s) => (ctx.rows.find((r) => r.id === s.feeder.device) || {}).present;
  let fed = 0, gone = null, empty = null;
  ASSIGN.forEach((ids, i) => {
    const mine = all.filter((s) => ids.some((p) => onRow(p, s.id)));
    const pick = rowPick(mine, presentOf), svc = pick && pick.svc;
    const via = svc ? null : mine.find((s) => reach.has(s.id)), shown = svc || via;
    const lv = pick ? pick.lv : assignRow(via, null);
    names[i].className = `asg-svc${lv.name ? ` ${lv.name}` : ''}`;
    devs[i].className = `asg-dev${shown ? '' : ' none'}${lv.device ? ` ${lv.device}` : ''}`;
    devs[i].textContent = svc ? withMore(ctx.serialOf(svc.feeder), pick.more) : via ? reach.get(via.id) : '—';
    pips[i].className = shown ? (lv.device || lv.name || 'on') : 'o';
    if (shown) fed += 1;
    if (pick && pick.gone && gone == null) gone = names[i].textContent;
    if (!shown && empty == null) empty = names[i].textContent;
  });
  const missing = gone || empty;                                                         // the amber's reason first
  $('asg-face').textContent = t('layout.assign.face', { n: fed, of: ASSIGN.length });   // "6 of 7"
  $('asg-line').textContent = missing ? t('layout.assign.missing', { svc: missing }) : t('layout.assign.all');
  const onTile = all.filter((s) => ASSIGN.some((ids) => ids.some((p) => onRow(p, s.id))));
  cardState(card, assignState(onTile, new Set(reach.keys())));
}
