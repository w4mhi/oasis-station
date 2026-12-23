import { listen, stream } from './listen.js';

function audioRow(root, node, t, url, keepWidest, atLimit) {
  const row = node('div', 'eoc-ch');
  const title = node('b', '');
  const button = node('button', 'sbtn ok', t('eoc.audio.listen'));
  const mute = node('button', 'sbtn', t('eoc.audio.mute'));
  const slider = node('input', '');
  slider.type = 'range';
  slider.value = '50';
  slider.setAttribute('aria-label', t('eoc.audio.volume'));
  const controls = node('div', 'eoc-ctl');
  const signal = node('span', 'con-dot');
  const heard = node('small', '');
  const error = node('small', '');
  controls.append(signal, mute, slider);
  row.append(title, button, controls, heard, error);
  root.append(row);
  keepWidest(button, ['eoc.audio.listen', 'eoc.audio.stop']);
  let playing = null, muted = false;
  function volume() {
    mute.setAttribute('aria-pressed', String(muted));
    playing?.volume(muted ? 0 : Number(slider.value) / 100);
  }
  function render() {
    button.textContent = playing ? t('eoc.audio.stop') : t('eoc.audio.listen');
    button.className = playing ? 'sbtn cancel' : 'sbtn ok';
    button.setAttribute('aria-pressed', String(Boolean(playing)));
    mute.disabled = slider.disabled = !playing;
    error.hidden = !error.textContent;
    volume();
  }
  function stop() {
    playing?.stop();
    playing = null;
    render();
  }
  function ended(full) {
    error.textContent = full ? t('eoc.audio.full') : t('eoc.audio.ended');
    stop();
  }
  slider.oninput = volume;
  mute.onclick = () => { muted = !muted; volume(); };
  button.onclick = () => {
    if (playing) return stop();
    if (atLimit()) {
      error.textContent = t('eoc.audio.limit');
      render();
      return;
    }
    error.textContent = '';
    try { playing = listen(url, ended); } catch { ended(false); }
    render();
  };
  render();
  return {
    listening: () => Boolean(playing),
    remove() { stop(); row.remove(); },
    update({ hz, mode, label, source }, db, busy, last) {
      const name = label || (source === 'scan' ? t('eoc.audio.scan') : t('eoc.audio.dial'));
      title.textContent = name + ' · ' + (hz / 1e6).toFixed(6) + ' MHz ' + mode;
      signal.className = busy ? 'con-dot up' : 'con-dot';
      signal.textContent = db == null ? '—' : (busy ? t('eoc.audio.busy') : t('eoc.audio.quiet')) + ' ' + db + ' dB';
      heard.textContent = t('eoc.audio.last') + ' · ' + (last ? new Date(last * 1000).toISOString().slice(11, 19) : '—');
    },
  };
}

export function channelPanel(root, node, t, keepWidest, count = () => {}) {
  const rows = new Map(), heard = new Map();
  let pos, active = false, page = true, feed, retry, base, catalogue = [];
  // Reserve connections for MONITOR's spectrum, activity and dial audio.
  const atLimit = () => [...rows.values()].filter(row => row.listening()).length >= 2;
  function clear(message = '') {
    for (const row of rows.values()) row.remove();
    rows.clear();
    catalogue = [];
    heard.clear();
    count(0);
    root.textContent = message;
  }
  function frame(data) {
    for (const [time, levels] of data.history || data.seconds || []) {
      for (const key of Object.keys(levels)) heard.set(key, time);
    }
    for (const item of data.heard || []) {
      const key = item.hz + 'NFM';
      if (item.kept && item.last && item.last > (heard.get(key) || 0)) heard.set(key, item.last);
    }
    for (const [key, time] of heard) {
      if (time <= data.time - 180) heard.delete(key);
    }
    if (data.channels) {
      catalogue = data.channels;
      const keys = new Set(catalogue.map(c => c.hz + c.mode));
      for (const key of heard.keys()) if (!keys.has(key)) heard.delete(key);
      for (const [key, row] of rows) {
        if (!keys.has(key)) { row.remove(); rows.delete(key); }
      }
      if (!catalogue.length) root.textContent = data.available ? t('eoc.audio.empty') : t('eoc.audio.offline');
      else if (!rows.size) root.textContent = '';
    }
    count(heard.size);
    for (const channel of catalogue) {
      const { hz, mode } = channel;
      const key = hz + mode;
      if (!rows.has(key)) rows.set(key, audioRow(root, node, t, base + '/channel-audio?hz=' + hz + '&mode=' + mode, keepWidest, atLimit));
      const db = data.levels[key];
      const busy = db >= Math.max(3, data.sql_db);
      rows.get(key).update(channel, db, busy, heard.get(key));
    }
  }
  async function connect() {
    const controller = feed = new AbortController();
    const decoder = new TextDecoder();
    let pending = '';
    const timer = setTimeout(() => controller.abort(), 5000);
    try {
      const response = await fetch('/api/receiver/status', { signal: controller.signal, cache: 'no-store' });
      const status = await response.json();
      if (!status.running || !status.stream_port || feed !== controller) return;
      clearTimeout(timer);
      base = location.protocol + '//' + location.hostname + ':' + status.stream_port;
      await stream(base + '/monitor?channels=1', controller, () => {}, bytes => {
        const lines = (pending + decoder.decode(bytes, { stream: true })).split('\n');
        pending = lines.pop();
        for (const line of lines) if (line) frame(JSON.parse(line));
      });
    } catch { /* Retry discovery only. */ }
    finally {
      clearTimeout(timer);
      if (feed === controller) {
        feed = null;
        clear(t('eoc.audio.offline'));
        retry = setTimeout(() => { retry = null; sync(); }, 3000);
      }
    }
  }
  function sync() {
    if (!page || document.hidden || !active || !pos || pos === 'wall') {
      clearTimeout(retry);
      retry = null;
      feed?.abort();
      feed = null;
      clear();
    } else if (!feed && !retry) connect();
  }
  document.addEventListener('visibilitychange', sync);
  window.addEventListener('pagehide', () => { page = false; sync(); });
  window.addEventListener('pageshow', () => { page = true; sync(); });
  return {
    receiver(value) { active = value; sync(); },
    position(value) { pos = value; sync(); },
  };
}
