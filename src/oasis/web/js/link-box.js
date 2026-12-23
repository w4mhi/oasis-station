// A stream's state in the bar's first cell, in its box: LIVE green,
// RECONNECTING amber, OFFLINE red. onStatus: the stream's own (the control
// bus's from /js/events.js, the traffic bus's from the traffic plugin).

import { t } from '/js/texts.js';

const TEXT = { live: 'stream.live', reconnecting: 'stream.reconnecting', offline: 'stream.offline' };
const CLASS = { live: 'up', reconnecting: 'warn', offline: 'down' };

export function linkBox(el, onStatus) {
  onStatus((s) => {
    el.textContent = t(TEXT[s]);
    el.className = `con-badge con-box ${CLASS[s]}`;
  });
}
