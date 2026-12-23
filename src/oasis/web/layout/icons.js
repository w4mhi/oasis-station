// Station icons as inline SVG (from the 2026-10-08 design): no font needed, so
// the Pi's Chromium draws them like any browser; 16x16, 1.5 stroke,
// currentColor, so an icon takes its card's state colour.

const svg = (body, fill = false) => '<svg class="ico" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" '
  + `fill="${fill ? 'currentColor' : 'none'}" stroke="${fill ? 'none' : 'currentColor'}" `
  + `stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;

export const ICONS = {
  // USB trident: arrow, round branch, square branch, round base.
  usb: svg('<path d="M8 3.5v9"/><path d="M6.6 4.6 8 2.2l1.4 2.4z" fill="currentColor"/>'
    + '<path d="M8 10 4.6 8.2V6.4"/><circle cx="4.6" cy="5.4" r="1"/>'
    + '<path d="M8 11.4l3.4-1.8V7.8"/><rect x="10.5" y="5.8" width="1.8" height="1.8" fill="currentColor" stroke="none"/>'
    + '<circle cx="8" cy="13.2" r="1.3" fill="currentColor" stroke="none"/>'),
  // Ethernet: an RJ45 port face with its contacts.
  net: svg('<path d="M2.5 4h11v7.5h-2.8V13H5.3v-1.5H2.5z"/><path d="M5.5 6.5v1.8M7.2 6.5v1.8M8.8 6.5v1.8M10.5 6.5v1.8"/>'),
  // Web server: two rack units, a status light and a vent each.
  server: svg('<rect x="2.5" y="2.5" width="11" height="4.6" rx="1"/><rect x="2.5" y="8.9" width="11" height="4.6" rx="1"/>'
    + '<path d="M8.5 4.8h2.8M8.5 11.2h2.8"/><circle cx="5" cy="4.8" r=".9" fill="currentColor" stroke="none"/>'
    + '<circle cx="5" cy="11.2" r=".9" fill="currentColor" stroke="none"/>'),
  // CPU: the die and its pins.
  cpu: svg('<rect x="4.2" y="4.2" width="7.6" height="7.6" rx="1"/><rect x="6.6" y="6.6" width="2.8" height="2.8" rx=".4"/>'
    + '<path d="M6.5 1.8v2.4M9.5 1.8v2.4M6.5 11.8v2.4M9.5 11.8v2.4M1.8 6.5h2.4M1.8 9.5h2.4M11.8 6.5h2.4M11.8 9.5h2.4"/>'),
  // Weather: a storm cloud.
  weather: svg('<path d="M4.6 10.4a2.4 2.4 0 0 1-.2-4.8 3.6 3.6 0 0 1 7-.6 2.7 2.7 0 0 1 .4 5.4"/>'
    + '<path d="M8.6 8.6 7 11.4h2.2L7.6 14.2"/>'),
  // RF: a mast radiating.
  rf: svg('<path d="M8 7.6V14M6 14h4"/><circle cx="8" cy="6.4" r="1.1" fill="currentColor" stroke="none"/>'
    + '<path d="M5.9 4.3a3 3 0 0 0 0 4.2M10.1 4.3a3 3 0 0 1 0 4.2"/>'
    + '<path d="M4 2.4a5.6 5.6 0 0 0 0 8M12 2.4a5.6 5.6 0 0 1 0 8"/>'),
  // Console: a terminal window with a prompt.
  console: svg('<rect x="1.8" y="2.8" width="12.4" height="10.4" rx="1.5"/><path d="M4.6 6.4 6.6 8l-2 1.6M8.2 10.2h3.2"/>'),
  // Plane: an airliner from above, filled so it reads at 12 px.
  plane: svg('<path d="M8 1.2c.6 0 1 .6 1 1.4v3.6l5.2 3.1v1.5L9 9.2v3l1.6 1.2v1.2L8 13.9l-2.6.7v-1.2L7 12.2v-3l-5.2 1.6V9.3L7 6.2V2.6c0-.8.4-1.4 1-1.4z"/>', true),
  // GPS: the traffic map's heading arrow, filled: a position with a course.
  gps: svg('<path d="M8 1.6l5.4 12.6L8 10.9l-5.4 3.3z"/>', true),
  // Wi-Fi: three arcs over a point.
  wifi: svg('<path d="M1.8 6.2a9 9 0 0 1 12.4 0M3.9 8.6a6 6 0 0 1 8.2 0M6 11a3 3 0 0 1 4 0"/>'
    + '<circle cx="8" cy="13.2" r="1" fill="currentColor" stroke="none"/>'),
  // System health: a pulse.
  health: svg('<path d="M1.5 8.5h3l1.6-4 2.6 8 1.8-5.2 1 1.2h3"/>'),
  // Warnings: a warning triangle with its mark.
  alert: svg('<path d="M8 2.2 14.3 13.3H1.7z"/><path d="M8 6.4v3.2"/><circle cx="8" cy="11.4" r=".8" fill="currentColor" stroke="none"/>'),
  // Data: a database cylinder.
  data: svg('<ellipse cx="8" cy="3.9" rx="5" ry="1.9"/><path d="M3 3.9v8.2c0 1 2.2 1.9 5 1.9s5-.9 5-1.9V3.9"/>'
    + '<path d="M3 8c0 1 2.2 1.9 5 1.9s5-.9 5-1.9"/>'),
};
