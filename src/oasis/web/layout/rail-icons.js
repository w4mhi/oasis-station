// The rail's glyphs, inline SVG (no font: the Pi's Chromium draws them like any
// browser), 24x24, currentColor. One per group of panels and per section of
// page links, by its id in layout.json; anything else gets the plain page.

const svg = (d) => '<svg class="rail-ico" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" '
  + `stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;

const PATHS = {
  // A mast radiating.
  air: 'M12 20V10M12 10l-5 10M12 10l5 10M8.5 6.5a5 5 0 0 1 7 0M6 4a8.5 8.5 0 0 1 12 0M12 9.6v.4',
  messages: 'M3.5 6.5h17v11h-17zM3.5 7l8.5 6 8.5-6',
  // A folded map.
  maps: 'M3.5 6.5l5.5-2 6 2 5.5-2v13l-5.5 2-6-2-5.5 2zM9 4.5v13M15 6.5v13',
  // A board on its feet, a display and a connector.
  station: 'M4 7h16v10H4zM8 17v3M16 17v3M7 10h4M7 13h2M15 10.5h2v3h-2z',
  sysop: 'M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1'
    + 'M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1',
  procedure: 'M6 4h12v16H6zM9 8h6M9 12h6M9 16h4',
  lookup: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5L20 20',
  // A form: boxes to tick, lines to fill.
  forms: 'M5 3.5h14v17H5zM8 8h2v2H8zM12.5 9H16M8 13h2v2H8zM12.5 14H16M8 17.5h8',
  library: 'M5 4h5v16H5zM10 4h4v16h-4zM15.2 5.2l3.8-.9 3 14-3.8.9z',
  // A calculator.
  tools: 'M5 3.5h14v17H5zM8 7h8v3H8zM8.5 13.5h.1M12 13.5h.1M15.5 13.5h.1M8.5 17h.1M12 17h.1M15.5 17h.1',
  all: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  page: 'M7 3.5h7l4 4v13H7zM14 3.5v4h4',
};

export const railIcon = (id) => svg(PATHS[id] || PATHS.page);
export const known = (id) => id in PATHS;
