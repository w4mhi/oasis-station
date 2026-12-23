// A card whose feature is not installed (the maintainer, 2026-10-25): OASIS, big, a dim
// blue, and "Install <feature>" under it; the card keeps its top line, its other parts hide.
import { t } from '/js/texts.js';

/** Show or take away the face on card; key names its feature's sentence. */
export function installFace(card, key, on) {
  if (on && !card.querySelector(':scope > .k-noinst')) {
    const face = Object.assign(document.createElement('div'), { className: 'k-noinst' });
    face.append(Object.assign(document.createElement('b'), { textContent: t('kiosk.name') }),
      Object.assign(document.createElement('span'), { textContent: t(key) }));
    card.append(face);
  }
  card.classList.toggle('noinst', Boolean(on));
}
