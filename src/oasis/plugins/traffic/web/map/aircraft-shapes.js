// Old oasis's aircraft shapes (maps/traffic/map.html AC_SHAPES, common/js/adsb.js
// acShapeFor): top-down silhouettes, nose up so a rotation by the course points
// them the way they fly. Each shape has its own square viewBox (vb).

export const AC_SHAPES = {
  // Small aircraft (A1/A2): straight, thin GA wings.
  small: { vb: 24, paths: ['M12 2.4C12.5 2.4 12.8 3.6 12.8 5.8L12.8 9.5 20.5 10.9 20.5 12.4 12.8 11.7 12.8 17.6 15 19.4 15 20.4 12 19.4 9 20.4 9 19.4 11.2 17.6 11.2 11.7 3.5 12.4 3.5 10.9 11.2 9.5 11.2 5.8C11.2 3.6 11.5 2.4 12 2.4Z'] },
  // Big aircraft (A3/A4/A5): swept wings; also the fallback.
  big: { vb: 24, paths: ['M12 1.4C12.9 1.4 13.2 3.4 13.2 6.2L13.2 8.8 22 15.2 22 17.2 13.2 13.2 13.2 18.4 15.8 20.8 15.8 21.8 12 20.3 8.2 21.8 8.2 20.8 10.8 18.4 10.8 13.2 2 17.2 2 15.2 10.8 8.8 10.8 6.2C10.8 3.4 11.1 1.4 12 1.4Z'] },
  // Helicopter (A7): body and tail boom, a rotor turned 45 degrees. Parts filled
  // separately so the rotor over the body leaves no winding holes.
  heli: { vb: 24, paths: [
    'M12 6.2C13.5 6.2 14.3 7.6 14.3 9.3 14.3 10.7 13.5 11.7 12.6 12L12.6 18.4 14 18.9 14 19.9 12 19.2 10 19.9 10 18.9 11.4 18.4 11.4 12C10.5 11.7 9.7 10.7 9.7 9.3 9.7 7.6 10.5 6.2 12 6.2Z',
    'M17.23 15.93 18.93 14.23 6.77 2.07 5.07 3.77Z',
    'M5.07 14.23 6.77 15.93 18.93 3.77 17.23 2.07Z'] },
  // Glider or parachute (B1/B2): very wide thin wings.
  glider: { vb: 100, paths: ['M48 15 C48 15 46 25 46 38 L2 45 C1 45.2 1 46.8 2 47 L46 48 L46 80 L35 88 C34 89 34 90 36 90 L48 87 L48 93 C48 95 52 95 52 93 L52 87 L64 90 C66 90 66 89 65 88 L54 80 L54 48 L98 47 C99 46.8 99 45.2 98 45 L54 38 C54 25 52 15 52 15 Z'] },
  // Surface vehicle (C1/C2): a rounded rectangle.
  ground: { vb: 24, paths: ['M6.5 7.5 17.5 7.5Q19 7.5 19 9L19 15Q19 16.5 17.5 16.5L6.5 16.5Q5 16.5 5 15L5 9Q5 7.5 6.5 7.5Z'] },
  // Military or unidentified: a flying-wing delta.
  mil: { vb: 24, paths: ['M12 2.5 20.5 20 12 15.5 3.5 20Z'] },
};

export const CATEGORY_SHAPE = {
  A1: 'small', A2: 'small', A3: 'big', A4: 'big', A5: 'big', A7: 'heli',
  B1: 'glider', B2: 'glider', C1: 'ground', C2: 'ground',
};

// A known category always wins (a military transport still looks like its type);
// otherwise military confirmed is filled, suspected hollow, else the big jet.
export function shapeFor(row) {
  if (CATEGORY_SHAPE[row.category]) return { key: CATEGORY_SHAPE[row.category], filled: true };
  if (row.military === 'confirmed') return { key: 'mil', filled: true };
  if (row.military === 'suspected') return { key: 'mil', filled: false };
  return { key: 'big', filled: true };
}
