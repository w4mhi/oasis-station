// A panel that takes the whole board (layout.json "full": BENCH, decided with the
// maintainer 2026-10-08): the masthead and the rail stay (the station keeps being
// watched). CLOSE at the end of its header, or Esc, goes back
// to the panel before it; while the panel says it is busy (a run: its page event
// oasis:busy) neither works, nor another tab: STOP ends the run, then they do.
// Per browser: a run never moves another screen.

import { t } from '/js/texts.js';

const st = { id: null, close: null, busy: {}, btn: null };

function paint() {
  if (!st.btn) {
    document.querySelectorAll('#panel-tabs [role="tab"]:disabled').forEach((b) => { b.disabled = false; b.title = ''; });
    return;
  }
  const busy = !!st.busy[st.id];
  st.btn.disabled = busy;
  st.btn.title = busy ? t('layout.panel.close_busy') : '';
  document.querySelectorAll('#panel-tabs [role="tab"]').forEach((b) => {
    b.disabled = busy && b.dataset.panel !== st.id;
    b.title = b.disabled ? t('layout.panel.close_busy') : '';
  });
}

/** After a panel is shown: full or not, and how to go back. */
export function shown(id, full, container, close) {
  document.querySelector('.board').classList.toggle('board-full', full);
  st.id = full ? id : null;
  st.close = close;
  st.btn = full ? container.querySelector('.panel-close') : null;
  if (full && !st.btn) {
    st.btn = document.createElement('button');
    st.btn.type = 'button';
    st.btn.className = 'sbtn close panel-close';
    st.btn.textContent = t('layout.panel.close');
    st.btn.addEventListener('click', () => { if (!st.busy[st.id]) st.close(); });
    (container.querySelector('.panel-hdr') || container).append(st.btn);
  }
  paint();
}

document.addEventListener('oasis:busy', (ev) => {
  st.busy[ev.detail.panel] = !!ev.detail.busy;
  paint();
});
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && st.id && !st.busy[st.id]) st.close();
});
