// The kiosk's section in Setup: SHOW ON THE KIOSK (layout-picker.js).
import { mount as picker } from './layout-picker.js';

export function mount(root) {
  return picker(root.querySelector('.kl-root'));
}
