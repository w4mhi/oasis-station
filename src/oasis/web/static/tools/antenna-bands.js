// The antenna calculator's band buttons. Pure: imports under node --test.

// With no band plan: inside every region's allocation, so usable anywhere.
export const WORLD = [
  ['160m', 1.905], ['80m', 3.650], ['60m', 5.359], ['40m', 7.100], ['30m', 10.125], ['20m', 14.175], ['17m', 18.118],
  ['15m', 21.225], ['12m', 24.940], ['10m', 28.850], ['6m', 51.000], ['2m', 145.000], ['70cm', 435.000], ['23cm', 1270.000],
].map(([label, f]) => ({ label, f }));

const MAX_MHZ = 1300;                                                   // the calculator's top
const centre = (b) => Math.round((b.lo + b.hi) / 2 / 1000) / 1000;      // MHz, to the kHz

/** The plan's amateur bands (js/band-plan.js amateurBands) from 160 m up, each at its centre. */
export function presets(bands) {
  if (!bands || !bands.length) return WORLD;
  return bands.filter((b) => b.lo >= 1.8e6 && centre(b) <= MAX_MHZ).sort((a, b) => a.lo - b.lo)
    .map((b) => ({ label: b.label, f: centre(b) }));
}
