// A card whose service runs alone and reaches out over the internet (Winlink
// over telnet; layout.json "link" names its plugin's topic). No radio connected:
// ACTIVE on INTERNET, or, with no internet, every unconnected card's dim NO DEVICE.

const links = {};

export function followLinks(cards, paint, subscribe) {
  cards.filter((c) => c.link).forEach((c) => subscribe(c.link, (env) => { links[c.link] = env.data || null; paint(c); }));
}

// {state, word, sub} overriding the card, or null to paint the service as it is.
export function linkView(c, svc, data = links[c.link]) {
  if (!c.link || !svc || !svc.installed || svc.feeder) return null;
  if ((data || {}).internet === false) return { state: 'absent', word: 'state.no_device', sub: '—' };
  return svc.state === 'active' ? { sub: 'layout.service.internet' } : null;
}
