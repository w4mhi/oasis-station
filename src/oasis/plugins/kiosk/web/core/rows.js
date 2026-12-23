// A card's list as long as its card allows (the maintainer, 2026-10-24): as many
// whole rows as fit the section's height, at most MAX, counted again whenever the
// card's size changes (another screen, a reload). The section takes the room
// between the card's top lines and its foot (kiosk.css .k-heard .acs).

export const MAX = 8;
const ROW = '<div class="ac"><b class="c"></b><span class="a"></span><span class="d"></span></div>';

/** Keep box filled with rows; changed(n) after the count moves. */
export function fitRows(box, changed = () => {}, max = MAX) {
  let n = -1;
  const fit = () => {
    let rows = box.querySelectorAll('.ac');
    if (!rows.length) { box.insertAdjacentHTML('beforeend', ROW); rows = box.querySelectorAll('.ac'); }
    const gap = parseFloat(getComputedStyle(box).rowGap) || 0;
    const sep = box.querySelector('.sep');
    const used = sep ? sep.getBoundingClientRect().height + parseFloat(getComputedStyle(sep).marginTop)
      + parseFloat(getComputedStyle(sep).marginBottom) + gap : 0;
    const one = rows[0].getBoundingClientRect().height + gap;
    const want = one > gap ? Math.max(1, Math.min(max, Math.floor((box.clientHeight - used + gap) / one))) : 1;
    if (want === n) return;
    while (box.querySelectorAll('.ac').length < want) box.insertAdjacentHTML('beforeend', ROW);
    while (box.querySelectorAll('.ac').length > want) box.lastElementChild.remove();
    n = want;
    changed(n);
  };
  new ResizeObserver(fit).observe(box);
  fit();
}
