// Both views use the same link-loss timestamp.

import { onStatus } from '/js/events.js';
import { formatDate, t } from '/js/texts.js';

const hhmmss = (d) => formatDate(d, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });

export function start() {
  let lost = null;
  const compact = document.getElementById('compact-link');
  const banner = document.createElement('div');
  banner.className = 'link-banner';
  banner.hidden = true;
  document.getElementById('tiles').append(banner);
  onStatus((s) => {
    document.body.classList.toggle('link-down', s !== 'live');
    document.body.classList.toggle('link-off', s === 'offline');
    if (s === 'live') {
      compact.textContent = '';
      lost = null;
      banner.hidden = true;
      return;
    }
    if (lost == null) lost = Date.now();
    const time = hhmmss(new Date(lost));
    banner.textContent = t('layout.link.lost', { time });
    banner.hidden = s !== 'offline';
    compact.textContent = banner.hidden ? t('stream.reconnecting') : t('layout.compact.offline', { time });
  });
}
