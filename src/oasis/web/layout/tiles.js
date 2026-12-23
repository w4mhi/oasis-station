// The masthead's tiles: a click on a tile's face opens its drawer under it
// (the rest of what the card holds); one open at a time; Esc, a click
// elsewhere or the same face again closes it. Buttons inside the drawer work
// as they did on the card.

let open = null;

function set(tile, on) {
  tile.setAttribute('aria-expanded', on ? 'true' : 'false');
  // A tile in the right half opens its drawer leftwards, so it stays on the screen.
  if (on) tile.classList.toggle('tile-left', tile.getBoundingClientRect().left > window.innerWidth / 2);
  open = on ? tile : null;
}

export function start() {
  const host = document.getElementById('tiles');
  host.addEventListener('click', (ev) => {
    const tile = ev.target.closest('.tile');
    const more = tile && tile.querySelector('.tile-more');
    if (!more || more.contains(ev.target)) return;           // the network tile has no drawer
    if (ev.target.closest('.tile-face button')) return;      // a button on the face (STATION) is its own
    if (open && open !== tile) set(open, false);
    set(tile, tile.getAttribute('aria-expanded') !== 'true');
  });
  host.addEventListener('keydown', (ev) => {
    const tile = ev.target.closest('.tile');
    if (tile && ev.target === tile && (ev.key === 'Enter' || ev.key === ' ')) {
      ev.preventDefault();
      tile.click();
    }
  });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && open) set(open, false); });
  document.addEventListener('click', (ev) => { if (open && !open.contains(ev.target)) set(open, false); });
}
