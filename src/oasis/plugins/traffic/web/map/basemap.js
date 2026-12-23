// The base map: the regions from /api/maps (GrayWolf's, the station's own
// data/maps/, a USB drive's), the last choice remembered in this browser, and
// how a region goes into the map. Only an OpenMapTiles archive draws (the
// picker, picker.js, flags another kind). With no region the page still works
// on a bare background.

import { archiveUrl } from '/js/map/engine.js';
import { baseStyle } from '/js/map/basemap-style.js';
import { REGION_KEY, bareStyle, boundsOf, regionsOf } from './map-model.js';

export async function listRegions() {
  try {
    return regionsOf((await (await fetch('/api/maps', { cache: 'no-store' })).json()).maps);
  } catch (_) {
    return [];
  }
}

export function remembered() {
  try { return window.localStorage.getItem(REGION_KEY); } catch (_) { return null; }
}

export function remember(value) {
  try { window.localStorage.setItem(REGION_KEY, value); } catch (_) { /* this browser's only */ }
}

// The map's first style: the region's, or the bare background with its glyphs.
export function styleFor(region, colours, units) {
  const style = baseStyle(region ? archiveUrl(region) : '', colours, { units });
  return region ? style : bareStyle(style);
}

export function fitRegion(map, region, animate = true) {
  const b = boundsOf(region);
  if (b) map.fitBounds(b, { padding: 24, animate });
}

// Another region into a running map: the archive swapped, or (from the bare
// background) the base layers added under the first overlay, beforeId.
export function applyRegion(map, region, colours, units, beforeId) {
  const src = map.getSource('basemap');
  if (src) {
    src.setUrl(archiveUrl(region));
  } else {
    const style = baseStyle(archiveUrl(region), colours, { units });
    map.addSource('basemap', style.sources.basemap);
    style.layers.slice(1).forEach((layer) => map.addLayer(layer, beforeId));
  }
  fitRegion(map, region);
}
