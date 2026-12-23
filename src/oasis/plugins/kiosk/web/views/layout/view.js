// LAYOUT on the kiosk (spec §5, idea 2): SHOW ON THE KIOSK in the display area, as in Setup.
// Setup cannot be opened here; the change is master's, so the PIN keypad asks (js/access.js).
import { t } from '/js/texts.js';
import { mount as picker } from '../../layout-picker.js';

export const id = 'layout';

export function mount(body, head) {
  head.textContent = t('kiosk.layout.title');
  body.classList.add('k-layout');
  picker(body);
}

export function show() {}
export function hide() {}
