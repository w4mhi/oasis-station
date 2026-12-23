// The forms' Winlink hand-off, as the net logger's (optional() in
// /web/panels/netlog/io.js): the sender is loaded only when the station has the
// `winlink_send` capability, so without the Winlink plugin there is no button.

import * as FB from '/js/form-backup.js';
import { toast } from './ics.js';

export async function sender() {
  try {
    const d = await (await fetch('/api/layout', { cache: 'no-store' })).json();
    if (!(d.capabilities || []).includes('winlink_send')) return null;
    return await import('/plugins/winlink/send.js');
  } catch (_) { return null; }
}

// The station's callsign and grid, read when the message is built.
export async function station() {
  try {
    const v = (await (await fetch('/api/station', { cache: 'no-store' })).json()).values || {};
    return { call: v.callsign || '', grid: v.grid || '' };
  } catch (_) { return { call: '', grid: '' }; }
}

// msg null means the form is empty: say what to add instead.
export function send(winlink, msg, empty) {
  if (!msg) { toast(empty, true); return; }
  winlink.fromPage(msg, (text, kind) => toast(text, kind === 'err'));
}

// A received RMS_Express_Form attachment, picked on this machine. apply(res, name)
// runs once the reader accepted it; a refusal is the reader's reason.
export function importForm(read, apply) {
  FB.pickLocal((text, name) => {
    const res = read(text);
    if (!res.ok) { toast(res.error || 'Could not read that file', true); return; }
    apply(res, name || 'that file');
  }, '.xml,.txt');
}
