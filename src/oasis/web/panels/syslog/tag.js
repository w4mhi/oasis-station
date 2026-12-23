// SYSLOG's tab tag: how many warnings and errors came that this screen has not
// seen, so STATION's button on the rail is marked: red for an error, amber for
// a warning. Opening SYSLOG clears it (/js/unseen.js).

import { follow } from '/js/unseen.js';

export function prime(tagEl) {
  follow(({ n, level }) => {
    tagEl.textContent = n ? String(n) : '';
    if (level) tagEl.dataset.level = level; else delete tagEl.dataset.level;
  });
}
