// The CPU tile's fan glyph (old oasis's), from the kernel's fan (sysinfo "fan").
// It spins only on evidence the air moves: the tachometer reads above zero, or,
// with no tachometer, the kernel commands a level above zero. Standing still it
// costs nothing (an endless animation holds a Pi's compositor at 60 fps, old
// oasis measured). Its colour is the CPU's temperature: 65 / 80 C, as the value.

export const FAN_SVG = '<svg class="cpu-fan" id="cpu-fan" viewBox="0 0 16 16" aria-hidden="true"><g fill="currentColor">'
  + [0, 120, 240].map((r) => `<path d="M8 8C4.6 7 4.8 2.4 8 2C10.4 3.4 10 6.4 8 8Z" transform="rotate(${r} 8 8)"/>`).join('')
  + '</g><circle cx="8" cy="8" r="1.5" fill="currentColor"/></svg>';

/** The glyph's classes for {state, max, rpm} (or null: no fan, hidden) at tempC. */
export function fanClass(fan, tempC) {
  if (!fan) return 'cpu-fan';
  const tone = tempC == null ? '' : tempC >= 80 ? ' hot' : tempC >= 65 ? ' warn' : ' ok';
  const turning = fan.rpm == null ? fan.state > 0 : fan.rpm > 0;
  return `cpu-fan show${tone}${turning ? ' spin' : ' static'}`;
}

// An SVG element's className is not a string: the class is set as an attribute.
export function paintFan(sample) {
  const el = document.getElementById('cpu-fan');
  if (el) el.setAttribute('class', fanClass(sample.fan, sample.cpu_temp_c));
}
