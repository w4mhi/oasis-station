// The player: one AudioContext, one queue. An announcement is a list of parts,
// {tone, args} | {text, tag} | {pause: ms}, played in order; its speech is
// fetched as soon as it is queued, so a WAV made while a tone sounds plays at
// once. stop() drops whatever is queued (a generation counter) and cuts the
// sentence sounding now: SOUND OFF is silence at once, never the end of a sentence.
//
// Chrome holds sound until the page has had a click (a reload loses it): the
// context stays "suspended" and resume() waits instead of failing, so the
// state is read, never assumed. An announcement that arrives while held is
// kept, the latest only, and played on unlock if it is under two minutes old.

export const MISSED_MAX_MS = 120000;

export function sayUrl(part) {
  return `/api/speech/say?text=${encodeURIComponent(part.text)}`
    + (part.tag ? `&kind=${encodeURIComponent(part.tag)}` : '');
}

// onSpeak(part, seconds) as each sentence starts to sound, onRest() when the
// announcement is over or dropped: what shows who is speaking (jenny.js).
// replay(): asked at the click, whether what was missed is still this page's to
// say (another page of this browser may have said it: turn.js).
export function createPlayer({ ctx, tones, fetchImpl = (...a) => fetch(...a), now = () => Date.now(),
  wait = (ms) => new Promise((res) => setTimeout(res, ms)), onSpeak = () => {}, onRest = () => {}, replay = () => true }) {
  let chain = Promise.resolve();
  let generation = 0;
  let pending = null;
  let current = null;               // the sentence sounding now, cut by stop()
  const listeners = [];
  const unlocked = () => ctx.state === 'running';

  async function wav(part) {
    const r = await fetchImpl(sayUrl(part));
    const body = await r.arrayBuffer();            // read even on an error: an unread body leaks
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return new Promise((res, rej) => ctx.decodeAudioData(body, res, rej));   // the callback form: older Chromium
  }

  const sound = (buffer) => new Promise((res) => {
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);
    src.onended = () => { if (current === src) current = null; res(); };
    current = src;
    src.start();
  });

  function play(parts) {
    const gen = generation;
    const ready = parts.map((p) => (p.text ? wav(p).catch(() => null) : null));
    chain = chain.then(async () => {
      for (let i = 0; i < parts.length && gen === generation; i += 1) {
        const p = parts[i];
        if (p.tone) await wait(1000 * tones[p.tone](ctx, ...(p.args || [])));
        else if (p.pause) await wait(p.pause);
        else {
          const buffer = await ready[i];
          if (buffer && gen === generation) {
            onSpeak(p, buffer.duration || 0);
            await sound(buffer);
          }
        }
      }
    }).catch(() => {}).then(onRest);
    return chain;
  }

  function announce(parts) {
    if (!unlocked()) {
      pending = { parts, at: now() };
      return null;
    }
    return play(parts);
  }

  ctx.addEventListener('statechange', () => {
    if (unlocked() && pending) {
      if (now() - pending.at < MISSED_MAX_MS && replay()) play(pending.parts);
      pending = null;
    }
    listeners.forEach((fn) => fn());
  });

  return {
    announce,
    unlocked,
    unlock: () => { if (!unlocked()) ctx.resume().catch(() => {}); },
    stop: () => {
      generation += 1;
      pending = null;
      if (current) { try { current.stop(); } catch (_) { /* already over */ } }
    },
    warm: (part) => fetchImpl(sayUrl(part), { method: 'HEAD' }).catch(() => {}),
    onChange: (fn) => listeners.push(fn),
  };
}
