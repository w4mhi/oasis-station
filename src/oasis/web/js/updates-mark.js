// UPDATES n beside NEW VERSION: installed features have an update waiting in
// Setup. From oasis-state's state.updates (a page that holds the stream), else
// asked from /api/updates when the page is looked at again. No timer.

/** The mark's words for a count; null hides it. */
export function words(count, t) {
  return Number.isInteger(count) && count > 0 ? { text: t('updates.mark', { n: count }), title: t('updates.mark.title') } : null;
}

async function ask() {
  try {
    const d = await (await fetch('/api/updates', { cache: 'no-store' })).json();
    return d.ok ? d.count : null;
  } catch (_) { return null; }
}

/** The mark in a page's bar, after NEW VERSION: a link to Setup, hidden while there is nothing. */
export async function mount(slot, subscribe) {
  const { t } = await import('/js/texts.js');
  const el = document.createElement('a');
  el.className = 'sbtn nav ver-upd';
  el.href = '/?panel=setup';
  el.hidden = true;
  slot.append(el);
  const show = (count) => {
    if (count == null) return;                    // no answer: the mark stays as it was
    const w = words(count, t);
    el.hidden = !w;
    if (w) { el.textContent = w.text; el.title = w.title; }
  };
  if (subscribe) { subscribe('state.updates', (env) => show((env.data || {}).count)); return; }   // retained: it arrives on subscribing
  show(await ask());
  const look = () => { if (!document.hidden) ask().then(show); };
  document.addEventListener('visibilitychange', look);
  window.addEventListener('pageshow', (ev) => { if (ev.persisted) look(); });
}
