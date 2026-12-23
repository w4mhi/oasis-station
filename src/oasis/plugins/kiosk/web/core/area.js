// The display area (the maintainer, 2026-10-25): the board right of TIME and NETWORK
// as one surface; a card tapped shows its view there, CLOSE gives the cards back.
// A view: {id, mount(body, head, tools), show(opts), hide()}; mounted once, kept. Its tools
// (READ) sit left of CLOSE, a rule between them.
import { t } from '/js/texts.js';

let box;
let shown = null;
const views = new Map();               // id -> its body

export function open(view, opts = {}) {
  const board = document.querySelector('.k-board');
  if (!box) {
    box = document.createElement('section');
    box.className = 'card k-area';
    box.innerHTML = '<div class="k-area-bar"><span class="k-area-head"></span><span class="k-area-tools"></span><button type="button" class="sbtn close"></button></div>';
    box.querySelector('.sbtn').addEventListener('click', close);
    board.append(box);
  }
  box.querySelector('.sbtn').textContent = t('layout.panel.close');
  if (shown && shown !== view) hide();
  if (!views.has(view.id)) {
    const body = Object.assign(document.createElement('div'), { className: 'k-area-body' });
    const head = Object.assign(document.createElement('span'), { className: 'k-area-own' });
    box.append(body);
    const tools = Object.assign(document.createElement('span'), { className: 'k-area-own' });
    box.querySelector('.k-area-head').append(head);
    box.querySelector('.k-area-tools').append(tools);
    views.set(view.id, { body, head, tools });
    view.mount(body, head, tools);
  }
  views.forEach((v, id) => { v.body.hidden = id !== view.id; v.head.hidden = id !== view.id; v.tools.hidden = id !== view.id; });
  shown = view;
  ['up', 'warn', 'down'].forEach((c) => box.classList.remove(c));   // the view sets its own state
  board.classList.add('area');
  view.show(opts);
}

function hide() {
  shown?.hide();
  shown = null;
}

export function close() {
  hide();
  document.querySelector('.k-board').classList.remove('area');
}
