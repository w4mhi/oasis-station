import { apply, t } from '/js/texts.js';
import { subscribe, onStatus } from '/js/events.js';

export function mount(side) {
  side.innerHTML = `
    <div class="tr-side-h con-card-h">
      <b data-text="eoc.watch"></b>
      <span class="tr-watch-count" role="status">—</span>
      <button class="sbtn nav" aria-expanded="true" aria-controls="tr-watch-body"></button>
    </div>
    <div id="tr-watch-body">
      <div class="tr-watch-status" role="status"></div>
      <button class="sbtn nav" data-text="eoc.refresh" hidden></button>
      <div class="tr-watch-items"></div>
    </div>`;
  apply(side);
  side.setAttribute('aria-label', t('eoc.watch'));
  const toggle = side.querySelector('.tr-side-h button'), body = side.querySelector('#tr-watch-body');
  const count = side.querySelector('.tr-watch-count'), items = side.querySelector('.tr-watch-items');
  const status = side.querySelector('.tr-watch-status'), retry = side.querySelector('#tr-watch-body button');
  let seq = -1, stream = 'reconnecting', failed = false, reading = false, dirty = false;

  function fold(collapsed) {
    body.hidden = collapsed;
    toggle.setAttribute('aria-expanded', String(!collapsed));
    toggle.title = t(collapsed ? 'eoc.watch.show' : 'eoc.watch.hide');
    toggle.setAttribute('aria-label', toggle.title);
    toggle.textContent = collapsed ? '«' : '»';
  }
  fold(false);
  toggle.onclick = () => fold(!body.hidden);

  function connection() {
    status.textContent = failed ? t('eoc.failed') : stream === 'live' ? '' : t(stream === 'offline' ? 'stream.offline' : 'stream.reconnecting');
    retry.hidden = !failed;
    side.classList.toggle('stale', failed || stream !== 'live');
  }

  function paint(data) {
    const cards = data.watches.map(entry => {
      const card = document.createElement('article');
      const meta = document.createElement('time'), text = document.createElement('div');
      meta.dateTime = new Date(entry.at * 1000).toISOString();
      meta.textContent = meta.dateTime.slice(11, 19) + ' UTC · ' + entry.author;
      text.textContent = entry.text;
      card.append(meta, text);
      return card;
    });
    count.textContent = String(cards.length);
    side.classList.toggle('pending', cards.length > 0);
    items.replaceChildren(...cards);
    if (!cards.length) items.textContent = t(data.start ? 'eoc.watch.empty' : 'eoc.none');
  }

  // Coalesce changes during a read without losing a later acknowledgement.
  async function refresh() {
    if (reading) { dirty = true; return; }
    reading = true;
    do {
      dirty = false;
      try {
        const response = await fetch('/api/eoc/watch', { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok || !data.ok) throw new Error();
        paint(data);
        seq = data.seq;
        failed = false;
      } catch { failed = true; }
      connection();
    } while (dirty);
    reading = false;
  }
  retry.onclick = refresh;
  subscribe('eoc.changed', e => { if (e.data.seq > seq) refresh(); });
  onStatus(next => {
    stream = next;
    connection();
    if (next === 'live') refresh();
  });
  if (stream !== 'live') refresh();
}
