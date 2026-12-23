// ADS-B helpers for TRAFFIC, ported from old oasis common/js/adsb.js and
// common/js/adsb-operators.js (adopted 2026-10-02: the old list's aircraft
// name and altitude colours).
//
// altColor   altitude (ft) -> the flight-level colour ramp; 'ground' -> sienna;
//            unknown -> a neutral grey. A data series, not a status colour.
// operator   flight id -> the airline's telephony name (ASA405 -> ALASKA), or
//            '' for a registration (N12345) or a carrier not in the table.

// ICAO 3-letter -> ATC telephony callsign. Old oasis's SEED (major carriers),
// hand-kept; the full table (OpenFlights airlines.dat, ODbL) was never built.
const OPERATORS = {
  AAL: 'AMERICAN', AAY: 'ALLEGIANT', ABX: 'ABEX', ACA: 'AIR CANADA', AFR: 'AIRFRANS',
  ANA: 'ALL NIPPON', ASA: 'ALASKA', ASH: 'AIR SHUTTLE', ATN: 'AIR TRANSPORT',
  AWI: 'AIR WISCONSIN', BAW: 'SPEEDBIRD', CPA: 'CATHAY', DAL: 'DELTA', DLH: 'LUFTHANSA',
  EDV: 'ENDEAVOR', ENY: 'ENVOY', EZY: 'EASY', FDX: 'FEDEX', FFT: 'FRONTIER FLIGHT',
  GTI: 'GIANT', HAL: 'HAWAIIAN', JAL: 'JAPAN AIR', JBU: 'JETBLUE', JIA: 'BLUE STREAK',
  KAL: 'KOREAN AIR', KLM: 'KLM', NKS: 'SPIRIT WINGS', QTR: 'QATARI', RPA: 'BRICKYARD',
  RYR: 'RYANAIR', SKW: 'SKYWEST', SWA: 'SOUTHWEST', UAE: 'EMIRATES', UAL: 'UNITED',
  UPS: 'UPS', VIR: 'VIRGIN', WJA: 'WESTJET',
};

// Upper bound (ft) -> colour, low to high; above the last, magenta.
const RAMP = [
  [1500, '#8d24d8'],   // indigo
  [3000, '#3939f7'],   // blue
  [6000, '#0080ff'],   // light blue
  [10000, '#00ffff'],  // cyan
  [14000, '#00ff80'],  // teal
  [18000, '#00ff00'],  // green
  [23000, '#80ff00'],  // chartreuse
  [28000, '#ffff00'],  // yellow
  [33000, '#ffcc00'],  // amber
  [38000, '#ff8000'],  // orange
  [43000, '#ff0000'],  // red
];
const ABOVE = '#ff00ff';    // magenta
const GROUND = '#a0522d';   // sienna
const UNKNOWN = '#b8c4d0';

export function altColor(alt) {
  if (alt === 'ground') return GROUND;
  if (alt == null) return UNKNOWN;
  const ft = Number(alt);
  if (!Number.isFinite(ft) || ft < 0) return UNKNOWN;
  const band = RAMP.find(([top]) => top >= ft);
  return band ? band[1] : ABOVE;
}

export function operator(flight, table = OPERATORS) {
  const m = String(flight || '').trim().toUpperCase().match(/^([A-Z]{3})\d/);
  return m ? table[m[1]] || '' : '';
}
