// THIS DEVICE: one cell for every page with protected actions (the maintainer,
// 2026-10-24: the same mechanism everywhere). REQUEST ACCESS while this device may
// not transmit; on a page with PIN actions, UNLOCK, then LOCK; nothing once the
// device may do all the page asks. Pressing a protected button still asks by itself
// (access.js); every cell repaints after any dialog or LOCK ('oasis-access' from access.js).

import * as access from '/js/access.js';
import { offer } from '/js/access-model.js';
import { t } from '/js/texts.js';
import { widest } from '/js/widest.js';

const WORDS = ['access.cell.ask', 'access.cell.waiting', 'access.pin.ok', 'access.lock'];

const LOOK = {
  ask: ['sbtn ok', 'access.cell.ask', 'access.cell.ask_tip'],
  waiting: ['sbtn nav', 'access.cell.waiting', 'access.cell.waiting_tip'],
  unlock: ['sbtn nav', 'access.pin.ok', 'access.cell.unlock_tip'],
  lock: ['sbtn close', 'access.lock', 'access.cell.lock_tip'],
};

/** Put the cell in a console bar (.con-bar) or a page head's actions; before: the
 *  element it goes in front of (default: HELP, else the end). Returns paint(), for show(). */
export function mount(host, needs, before = null) {
  const btn = document.createElement('button');
  btn.type = 'button';
  let cell = btn;
  if (host.classList.contains('con-bar')) {
    cell = document.createElement('div');
    cell.className = 'con-cell';
    const label = document.createElement('div');
    label.className = 'con-cell-l';
    label.textContent = t('access.cell');
    const value = document.createElement('div');
    value.className = 'con-cell-v con-cell-ctl';
    value.append(btn);
    cell.append(label, value);
  }
  cell.hidden = true;
  host.insertBefore(cell, before || host.querySelector(':scope > .help-cell'));
  let now = null;
  let sized = false;
  const paint = async () => {
    now = offer(await access.status(), needs);
    cell.hidden = !now;
    if (!now) return;
    const [cls, word, tip] = LOOK[now];
    btn.className = cls;
    btn.textContent = t(word);
    btn.title = t(tip);
    if (!sized && btn.offsetParent) { widest(btn, WORDS); sized = true; }   // measured once it shows
  };
  btn.addEventListener('click', async () => {
    if (now === 'ask' || now === 'waiting') await access.askDevice();
    else if (now === 'unlock') await access.askPin();
    else if (now === 'lock') await access.lock();
  });
  window.addEventListener('oasis-access', paint);
  paint();
  return paint;
}
