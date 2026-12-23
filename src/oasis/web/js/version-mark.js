// A page left open across a deploy runs the old code and says nothing. Every
// page remembers the version it loaded and marks when the station's is another:
// from oasis-state's state.version (a page that holds the stream), from the
// other OASIS pages in this browser (a BroadcastChannel), and by asking
// /api/version when the page is looked at again. No timer.

const CHANNEL = 'oasis.version';
const WAIT_MS = 3000;

/** see(version): the first is this page's own; onNew(version, mine) when the
 *  station's is another, onNew(null, mine) when it is this page's again. */
export function createWatch(onNew) {
  let mine = null;
  let told = null;
  return {
    see(version) {
      if (!version || typeof version !== 'string') return;
      if (mine == null) { mine = version; return; }
      const next = version === mine ? null : version;
      if (next === told) return;
      told = next;
      onNew(next, mine);
    },
  };
}

/** The station's version on disk, or null when the server does not answer. */
export async function ask() {
  try {
    const d = await (await fetch('/api/version', { cache: 'no-store' })).json();
    return d.disk || d.version || null;
  } catch (_) { return null; }
}

/** Reload only if the server answers: a page reloaded during a restart is the
 *  browser's error page, and a kiosk has no way back from it. false: it did not. */
export async function reload() {
  if (!await ask()) return false;
  location.reload();
  return true;
}

/** Follow the version; show(version or null, mine) is the page's own mark.
 *  subscribe: the page's bus (js/events.js), where it holds one. */
export async function follow(show, subscribe) {
  const watch = createWatch(show);
  let channel = null;
  try { channel = new BroadcastChannel(CHANNEL); } catch (_) { /* this page alone */ }
  const heard = (version) => {
    watch.see(version);
    if (channel && version) channel.postMessage(version);
  };
  watch.see(await ask());
  if (channel) channel.onmessage = (m) => watch.see(m.data);       // never passed on: no echo
  if (subscribe) subscribe('state.version', (env) => heard((env.data || {}).version));
  const look = () => { if (!document.hidden) ask().then(heard); };
  document.addEventListener('visibilitychange', look);
  window.addEventListener('pageshow', (ev) => { if (ev.persisted) look(); });
}

/** The mark in a page's bar: NEW VERSION x.y.z and RELOAD, hidden until there is one. */
export async function mount(slot, subscribe) {
  const { t } = await import('/js/texts.js');
  const el = document.createElement('span');
  el.className = 'ver-new';
  el.hidden = true;
  el.innerHTML = '<span class="ver-new-t"></span><button type="button" class="sbtn nav"></button>';
  const [words, btn] = el.children;
  btn.textContent = t('version.reload');
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    if (await reload()) return;
    btn.textContent = t('version.wait');
    setTimeout(() => { btn.textContent = t('version.reload'); btn.disabled = false; }, WAIT_MS);
  });
  slot.append(el);
  follow((version, mine) => {
    el.hidden = !version;
    if (!version) return;
    words.textContent = t('version.new', { version });
    el.title = t('version.new.title', { version, mine });
  }, subscribe);
}
