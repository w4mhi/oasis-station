// A button that folds what is under it: a double chevron (css/buttons.css draws
// it from aria-expanded), up while open and down while folded. Its word is the tip.
import { t } from '/js/texts.js';

export function setFold(button, open) {
  button.setAttribute('aria-expanded', String(open));
  button.title = t(open ? 'layout.compact.collapse' : 'layout.compact.expand');
  button.setAttribute('aria-label', button.title);
}
