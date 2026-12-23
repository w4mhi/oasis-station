// Station access, the parts a test can hold (js/access.js is the dialog).

const ASKS = { 401: 'access.needs_pin', 403: 'access.needs_device' };

/** What a reply asks for: 'access.needs_pin', 'access.needs_device', or null. */
export async function refusal(res) {
  const code = ASKS[res.status];
  if (!code) return null;
  const body = await res.clone().json().catch(() => null);
  return body && body.code === code ? code : null;
}

/** Wrap win.fetch once: a request refused for the PIN or for an approved device
 *  asks (ask(code) -> true once given), then goes again; anything else passes. */
export function wrapFetch(win, ask) {
  if (win.fetch.oasisAccess) return;
  const raw = win.fetch.bind(win);
  const wrapped = async (input, init) => {
    const res = await raw(input, init);
    if (String(input).startsWith('/api/access')) return res;
    const code = await refusal(res);
    return code && await ask(code) ? raw(input, init) : res;
  };
  wrapped.oasisAccess = true;
  win.fetch = wrapped;
}

/** Whether Setup is closed to this browser, from /api/access ({pin_set, master, here}). */
export const closed = (s) => Boolean(s) && (s.pin_set ? !s.master : !s.here);

/** What the cell offers: 'ask', 'waiting', 'unlock', 'lock' or null (hidden).
 *  s: /api/access; needs: the levels the page's actions need ('approved', 'master'). */
export function offer(s, needs) {
  if (!s) return null;
  const may = Boolean(s.device || s.here || s.master);
  if (needs.includes('approved') && !may) return s.request && s.request.state === 'pending' ? 'waiting' : 'ask';
  if (needs.includes('master') && s.pin_set) return s.master ? 'lock' : 'unlock';
  return null;
}
