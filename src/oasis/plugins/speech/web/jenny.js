// Jenny, the voice's face: while a sentence is spoken she is in the masthead's
// corner (core's layout/corner.js decides whether it is to be had), her lips
// moving, and she goes when the announcement ends. Two clips, 9 and 13
// seconds, each starting at rest: the shorter for a short sentence, looping
// if the words outlast it. Muted video plays without the click sound waits for.

import * as corner from '/layout/corner.js';

export const CLIPS = [{ seconds: 9.0, src: '/plugins/speech/jenny-9.mp4' }, { seconds: 12.9, src: '/plugins/speech/jenny-13.mp4' }];

/** The clip for a sentence of that many seconds. Pure. */
export const clipFor = (seconds) => (seconds <= CLIPS[0].seconds + 0.5 ? CLIPS[0] : CLIPS[1]);

/** shown(): whether this browser wants her (its own choice, SOUND's drawer). */
export function createJenny(shown = () => true, place = corner) {
  const videos = new Map();
  let live = null;
  const video = (clip) => {
    if (!videos.has(clip.src)) {
      const v = document.createElement('video');
      Object.assign(v, { src: clip.src, muted: true, loop: true, playsInline: true, preload: 'auto' });
      v.className = 'jenny';
      v.setAttribute('aria-hidden', 'true');
      videos.set(clip.src, v);
    }
    return videos.get(clip.src);
  };
  return {
    speak(text, seconds) {
      if (!shown()) return;
      if (live) { place.say(text); return; }           // already here: only her words change
      const v = video(clipFor(seconds));
      if (!place.take(v, text)) return;
      live = v;
      v.currentTime = 0;
      Promise.resolve(v.play()).catch(() => {});
    },
    rest() {
      if (!live) return;
      live.pause();
      live = null;
      place.release();
    },
  };
}
