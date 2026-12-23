// RECORDINGS on the bench: the recorded passes, newest first, each with what
// was decoded from it (the packets' count and callsigns, the pictures) and
// OPEN (the pictures, over the bench), DECODE, PLAY (one player for the card;
// never a Meteor IQ, which goes once its pictures are made: the row stays),
// DELETE (pressed twice: the second press within a few seconds deletes; the
// pictures are the operator's files and stay). DECODE AFTER REC: AUTO | BY
// HAND, station-wide (BY HAND unless changed). Read again while one decodes.

import { formatDate, t } from '/js/texts.js';
import * as D from './data.js';
import { duration, h } from './format.js';

const CONFIRM_MS = 4000;
const DECODING_POLL_MS = 3000;
const MB = 1024 * 1024;
const AFTER = { auto: 'satellites.bench.recs.auto', hand: 'satellites.bench.recs.hand' };
const COLS = ['satellites.bench.recs.col.when', 'satellites.bench.recs.col.sat', 'satellites.bench.recs.col.downlink',
  'satellites.bench.recs.col.length', 'satellites.bench.recs.col.size', 'satellites.bench.recs.col.decoded'];

function button(cls, key, onClick, title = null) {
  const b = h('button', `sbtn ${cls}`, t(key));
  b.type = 'button';
  if (title) b.title = title;
  b.addEventListener('click', onClick);
  return b;
}

/** The pictures of one recording, over the bench: PREV / NEXT, DOWNLOAD, CLOSE, Esc. */
function createViewer(host) {
  const el = h('div', 'sb-viewer');
  el.hidden = true;
  const img = h('img');
  img.alt = '';
  const name = h('span', 'sb-dim');
  const count = h('span', 'sb-v');
  const save = h('a', 'sbtn nav', t('satellites.map.recs.download'));
  let files = [], at = 0;
  const show = () => {
    const f = files[at];
    img.src = D.pictureUrl(f);
    name.textContent = f;
    count.textContent = t('satellites.bench.pic.of', { n: at + 1, of: files.length });
    save.href = D.pictureUrl(f, true);
    save.setAttribute('download', f);
  };
  const close = () => { el.hidden = true; };
  const bar = h('div', 'con-card-h sb-card-h');
  bar.append(h('b', null, t('satellites.bench.pic.title')), count, name, h('span', 'sm-sp'),
    button('nav', 'satellites.bench.pic.prev', () => { at = (at + files.length - 1) % files.length; show(); }),
    button('nav', 'satellites.bench.pic.next', () => { at = (at + 1) % files.length; show(); }), save,
    button('close', 'satellites.bench.pic.close', close));
  el.append(bar, img);
  host.appendChild(el);
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && !el.hidden) close(); });
  return { open(list) { files = list; at = 0; if (files.length) { show(); el.hidden = false; } } };
}

export function createRecordings(el, { viewerHost }) {
  el.classList.add('con-card', 'sb-card', 'sb-recs');
  const head = h('div', 'con-card-h sb-card-h');
  const used = h('span');
  const after = h('span', 'seg con-seg');
  const modes = {};
  for (const [m, key] of Object.entries(AFTER)) {
    const b = h('button', null, t(key));
    b.type = 'button';
    b.addEventListener('click', () => setAfter(m));
    modes[m] = b;
    after.appendChild(b);
  }
  head.append(h('b', null, t('satellites.map.recordings')), used, h('span', 'sm-sp'), h('span', 'sb-k', t('satellites.bench.recs.where')),
    h('span', 'sb-k', t('satellites.bench.recs.after')), after);
  const audio = h('audio', 'sb-player');
  audio.controls = true;
  audio.preload = 'none';
  audio.hidden = true;
  const cols = h('div', 'sb-rec sb-rec-head');
  for (const k of COLS) cols.appendChild(h('span', null, t(k)));
  cols.appendChild(h('span'));
  const body = h('div', 'sb-rec-list');
  el.append(head, audio, cols, body);
  const viewer = createViewer(viewerHost);
  let armed = null, mode = 'hand', poll = null, recording = null;

  async function setAfter(m) {
    try { mode = (await D.saveSettings({ decode_after: m })).decode_after; } catch (_) { /* unchanged */ }
    paintAfter();
    load();
  }
  function paintAfter() {
    for (const [m, b] of Object.entries(modes)) b.setAttribute('aria-pressed', String(m === mode));
  }

  function decoded(r) {
    const cell = h('span', 'sb-got');
    if (r.file === recording) {
      cell.append(h('span', 'con-badge con-box up', t('satellites.bench.recs.recording')),
        h('span', 'sb-dim', t(mode === 'auto' ? 'satellites.bench.recs.auto_when' : 'satellites.bench.recs.decode_when')));
      return cell;
    }
    if (r.decoding) { cell.appendChild(h('span', 'con-badge con-box warn', t('satellites.bench.recs.decoding'))); return cell; }
    const d = r.decoded;
    if (!d) { cell.appendChild(h('span', 'sb-dim', t(r.downlink_mode && !r.can_decode ? 'satellites.bench.recs.nothing' : 'satellites.bench.recs.not_yet'))); return cell; }
    if (d.lrpt && !d.lrpt.length) {                 // SatDump found no picture: the IQ stays, DECODE again
      cell.appendChild(h('span', 'con-badge con-box warn', t('satellites.bench.recs.no_picture')));
      return cell;
    }
    const pics = pictures(r);
    if (d.packets && d.packets.count) {
      cell.append(h('span', 'sb-chip up', t('satellites.bench.recs.packets_n', { n: d.packets.count })),
        h('span', 'sb-dim', d.packets.calls.slice(0, 4).join(', ') + (d.packets.calls.length > 4 ? ' …' : '')));
    }
    if (pics.length) {
      cell.appendChild(h('span', 'sb-chip bl', t(d.lrpt ? 'satellites.bench.recs.lrpt_n' : 'satellites.bench.recs.sstv_n', { n: pics.length })));
      for (const f of pics.slice(0, 4)) {
        const im = h('img', 'sb-thumb');
        im.src = D.pictureUrl(f);
        im.alt = '';
        im.addEventListener('click', () => viewer.open(pics));
        cell.appendChild(im);
      }
    }
    if (!pics.length && !(d.packets && d.packets.count)) cell.appendChild(h('span', 'sb-dim', t('satellites.bench.recs.none_found')));
    return cell;
  }

  function pictures(r) {
    const d = r.decoded || {};
    return [...(d.sstv || []), ...(d.lrpt || [])].map((p) => p.file);
  }

  function row(r) {
    const line = h('div', `sb-rec${r.file === recording ? ' live' : ''}`);
    const when = r.start ? formatDate(new Date(r.start * 1000), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }) : '';
    const dl = [r.freq_hz ? (r.freq_hz / 1e6).toFixed(3) : '', r.downlink_mode || r.mode || ''].filter(Boolean).join(' ');
    line.append(h('span', null, when), h('span', 'sb-call', r.name || r.file), h('span', null, dl),
      h('span', null, r.seconds != null ? duration(r.seconds) : ''),
      h('span', null, r.data === false ? '—' : t('satellites.map.recs.mb', { n: (r.bytes / MB).toFixed(1) })),
      decoded(r));
    const btns = h('span', 'sb-btns');
    if (r.file !== recording) {
      const pics = pictures(r);
      if (pics.length) btns.appendChild(button('nav', 'satellites.bench.recs.open', () => viewer.open(pics)));
      if (r.can_decode) {
        const dec = button('ok', 'satellites.bench.recs.decode', async () => {
          dec.disabled = true;
          try { await D.decode(r.file); } catch (_) { /* the list says */ }
          load();
        }, t('satellites.bench.recs.decode_tip'));
        dec.disabled = !!r.decoding;
        btns.appendChild(dec);
      }
      if (!r.iq) btns.appendChild(button('nav', 'satellites.map.recs.play', () => { audio.hidden = false; audio.src = D.recordingUrl(r.file); audio.play().catch(() => {}); }));
      btns.appendChild(button('cancel', armed === r.file ? 'satellites.map.recs.confirm' : 'satellites.map.recs.delete', async () => {
        if (armed !== r.file) {
          armed = r.file;
          setTimeout(() => { if (armed === r.file) { armed = null; load(); } }, CONFIRM_MS);
          return load();
        }
        armed = null;
        try { await D.deleteRecording(r.file); } catch (_) { /* gone, or the list says why */ }
        return load();
      }));
    }
    line.appendChild(btns);
    return line;
  }

  async function load() {
    clearTimeout(poll);
    let d;
    try {
      const [list, s] = await Promise.all([D.recordings(), D.settings()]);
      d = list;
      mode = s.decode_after || 'hand';
    } catch (_) {
      body.replaceChildren(h('p', 'sb-note', t('satellites.map.recs.none')));
      return;
    }
    paintAfter();
    const list = d.recordings || [];
    used.textContent = list.length ? t('satellites.map.recs.count', { n: list.length, mb: Math.round(d.bytes / MB), gb: Math.round(d.budget / 1024 / MB) }) : '';
    cols.hidden = !list.length;
    body.replaceChildren(...(list.length ? list.map(row) : [h('p', 'sb-note', t('satellites.map.recs.none'))]));
    if (list.some((r) => r.decoding)) poll = setTimeout(load, DECODING_POLL_MS);
  }

  /** The file being recorded now (the daemon's), or null: its row says so. */
  function recordingNow(file) {
    if (file === recording) return;
    recording = file;
    load();
  }

  return { load, recordingNow };
}
