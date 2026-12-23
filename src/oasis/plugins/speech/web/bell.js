// The hour bell (the speech plugin's own speaker): at the top of each UTC hour
// the chime (bell.chime), and in "voice" mode the time in Zulu and local with
// it (bell.voice). The first tick after a load only notes the hour, so a
// reload never rings.

export const TICK_MS = 1000;

/** [announcement, values] for the bell's mode at that moment. */
export function ring(voice, at, mode) {
  if (mode !== 'voice') return ['bell.chime', {}];
  return ['bell.voice', { utc: voice.words.clock(at.getUTCHours(), at.getUTCMinutes()),
    local: voice.words.clock(at.getHours(), at.getMinutes()) }];
}

export function start(voice, { now = () => new Date(), every = (fn) => setInterval(fn, TICK_MS) } = {}) {
  let hour = null;
  const tick = () => {
    const at = now();
    const h = at.getUTCHours();
    if (hour !== null && h !== hour && voice.mode() !== 'off') voice.say(...ring(voice, at, voice.mode()));
    hour = h;
  };
  tick();
  every(tick);
  return tick;
}
