// The voice's tones, drawn on the player's AudioContext: the hour chime (two
// strikes, 330 + 660 Hz) and Morse at 20 wpm (a message's <morse>: message.js).
// Each returns how long it sounds, in seconds.

function beep(ctx, freq, start, len, gain = 0.25) {
  const osc = ctx.createOscillator();
  const env = ctx.createGain();
  osc.frequency.value = freq;
  env.gain.setValueAtTime(0, start);
  env.gain.linearRampToValueAtTime(gain, start + 0.005);
  env.gain.setValueAtTime(gain, start + len - 0.005);
  env.gain.linearRampToValueAtTime(0, start + len);
  osc.connect(env).connect(ctx.destination);
  osc.start(start);
  osc.stop(start + len + 0.01);
}

function strike(ctx, start) {
  [330, 660].forEach((f) => {
    const osc = ctx.createOscillator();
    const env = ctx.createGain();
    osc.frequency.value = f;
    env.gain.setValueAtTime(0.2, start);
    env.gain.exponentialRampToValueAtTime(0.001, start + 0.85);
    osc.connect(env).connect(ctx.destination);
    osc.start(start);
    osc.stop(start + 0.9);
  });
}

export function chime(ctx) {
  const t0 = ctx.currentTime + 0.05;
  strike(ctx, t0);
  strike(ctx, t0 + 0.9);
  return 1.85;
}

const DIT = 0.06;                     // 20 wpm
const CODE = { A: '.-', B: '-...', C: '-.-.', D: '-..', E: '.', F: '..-.', G: '--.', H: '....', I: '..', J: '.---',
  K: '-.-', L: '.-..', M: '--', N: '-.', O: '---', P: '.--.', Q: '--.-', R: '.-.', S: '...', T: '-', U: '..-',
  V: '...-', W: '.--', X: '-..-', Y: '-.--', Z: '--..', 0: '-----', 1: '.----', 2: '..---', 3: '...--', 4: '....-',
  5: '.....', 6: '-....', 7: '--...', 8: '---..', 9: '----.', '/': '-..-.', '?': '..--..', '.': '.-.-.-', ',': '--..--',
  '=': '-...-', '+': '.-.-.', '-': '-....-' };

/** [[on, off]] in dits for a text: 1 between elements, 3 between letters, 7
 *  between words; a character Morse has no code for is left out. Pure. */
export function keying(text) {
  const out = [];
  String(text).toUpperCase().trim().split(/\s+/).forEach((word) => {
    [...word].map((ch) => CODE[ch]).filter(Boolean).forEach((code) => {
      [...code].forEach((el) => out.push([el === '-' ? 3 : 1, 1]));
      out[out.length - 1][1] = 3;
    });
    if (out.length) out[out.length - 1][1] = 7;
  });
  return out;
}

export function morse(ctx, text, freq = 620) {
  let t = ctx.currentTime + 0.05;
  const keys = keying(text);
  keys.forEach(([on, off]) => { beep(ctx, freq, t, on * DIT); t += (on + off) * DIT; });
  if (keys.length) t -= 4 * DIT;                 // what follows waits a letter's gap, not a word's
  return t - ctx.currentTime;
}

export const TONES = { chime, morse };
