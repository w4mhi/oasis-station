// A stalled fetch must release its slot even if the socket never reports EOF.
export async function stream(url, controller, begin, consume) {
  let timeout;
  function reset() {
    clearTimeout(timeout);
    timeout = setTimeout(() => controller.abort(), 5000);
  }
  reset();
  try {
    const response = await fetch(url, { signal: controller.signal, cache: 'no-store' });
    if (!response.ok) throw new Error(String(response.status));
    begin(response);
    const reader = response.body.getReader();
    while (!controller.signal.aborted) {
      const { value, done } = await reader.read();
      if (done || controller.signal.aborted) return;
      reset();
      consume(value);
    }
  } finally {
    clearTimeout(timeout);
    controller.abort();
  }
}

// One local context per playing row. Closing it also discards queued sound.
export function listen(url, ended) {
  const controller = new AbortController();
  const Context = window.AudioContext || window.webkitAudioContext || globalThis.AudioContext;
  const context = new Context();
  const gain = context.createGain();
  gain.connect(context.destination);
  let next = 0, low = null, rate, stopped = false;
  function stop() {
    if (stopped) return;
    stopped = true;
    clearTimeout(resumeTimer);
    controller.abort();
    context.close();
  }
  function play(bytes) {
    // HTTP may split a sample between chunks.
    const size = Math.floor((bytes.length + Number(low !== null)) / 2);
    if (!size) { low = bytes[0]; return; }
    const buffer = context.createBuffer(1, size, rate);
    const samples = buffer.getChannelData(0);
    let i = 0;
    for (let n = 0; n < size; n++) {
      const lo = low ?? bytes[i++];
      samples[n] = ((lo | bytes[i++] << 8) << 16 >> 16) / 32768;
      low = null;
    }
    low = bytes[i] ?? null;
    if (next > context.currentTime + 0.35) return;
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(gain);
    if (next < context.currentTime || !next) next = context.currentTime + 0.07;
    source.start(next);
    next += buffer.duration;
  }
  const resumeTimer = setTimeout(() => {
    stop();
    ended(false);
  }, 5000);
  async function run() {
    let full = false;
    try {
      await context.resume();
      clearTimeout(resumeTimer);
      if (stopped) return;
      await stream(url, controller, response => {
        rate = Number(response.headers.get('X-Audio-Rate'));
        if (rate !== 48000) throw new Error();
      }, play);
    } catch (error) {
      full = error.message === '503';
    } finally {
      if (!stopped) { stop(); ended(full); }
    }
  }
  run();
  return { stop, volume(value) { gain.gain.value = value; } };
}
