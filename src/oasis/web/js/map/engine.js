// The map engine: MapLibre GL + PMTiles over the station's offline archives.
//
//   await loadLibraries();
//   const map = createMap(el, { style: baseStyle(archiveUrl(entry), tokens()), units });
//
// The vendored libraries are classic UMD scripts (window.maplibregl,
// window.pmtiles), so they are injected once rather than imported. A page
// links /css/map.css, which brings MapLibre's own CSS into @layer common.

import { t as text } from '../texts.js';

export const LIBRARIES = ['/vendor/maplibre-gl.js', '/vendor/pmtiles.js'];
export const DEFAULT_VIEW = { center: [-98.35, 39.5], zoom: 3.2 };

let loading = null;

function inject(src, doc) {
  return new Promise((resolve, reject) => {
    const s = doc.createElement('script');
    s.src = src;
    s.addEventListener('load', resolve);
    s.addEventListener('error', () => reject(new Error(`${src} did not load`)));
    doc.head.appendChild(s);
  });
}

// Resolves with { maplibregl, pmtiles } once both are loaded and pmtiles:// is registered.
export function loadLibraries(doc = document) {
  if (!loading) {
    loading = Promise.all(LIBRARIES.map((src) => inject(src, doc))).then(() => {
      const { maplibregl, pmtiles } = window;
      if (!maplibregl || !pmtiles) throw new Error('map libraries missing');
      maplibregl.addProtocol('pmtiles', new pmtiles.Protocol().tile);
      return { maplibregl, pmtiles };
    });
  }
  return loading;
}

// The pmtiles:// URL MapLibre reads an archive from (an /api/maps entry, or source and name).
export function archiveUrl({ source, name }, origin = globalThis.location?.origin ?? '') {
  return `pmtiles://${origin}/api/maps/${encodeURIComponent(source)}/${encodeURIComponent(name)}.pmtiles`;
}

// Where to look at an archive from its /api/maps entry: its center, else the middle of its bounds.
export function viewOf(entry) {
  const [lon, lat, zoom] = entry?.center || [];
  if (Number.isFinite(lon) && Number.isFinite(lat) && (lon || lat)) {
    return { center: [lon, lat], zoom: Number.isFinite(zoom) && zoom > 0 ? zoom : 7 };
  }
  const [w, s, e, n] = entry?.bounds || [];
  if ([w, s, e, n].every(Number.isFinite)) return { center: [(w + e) / 2, (s + n) / 2], zoom: 7 };
  return { ...DEFAULT_VIEW };
}

export const scaleUnit = (units) => (units === 'metric' ? 'metric' : 'imperial');
export const zoomText = (zoom) => (Number.isFinite(zoom) ? zoom.toFixed(1) : '—');

// MapLibre's own control words, in the station's language.
export function mapLocale(t = text) {
  return {
    'AttributionControl.ToggleAttribution': t('map.toggle_attribution'),
    'Map.Title': t('map.title'),
    'NavigationControl.ResetBearing': t('map.reset_bearing'),
    'NavigationControl.ZoomIn': t('map.zoom_in'),
    'NavigationControl.ZoomOut': t('map.zoom_out'),
    'Popup.Close': t('map.close_popup'),
  };
}

class ZoomReadout {
  constructor(t) { this.t = t; }

  onAdd(map) {
    this.map = map;
    this.el = document.createElement('div');
    this.el.className = 'maplibregl-ctrl map-zoom';
    const label = document.createElement('span');
    label.className = 'map-zoom-lbl';
    label.textContent = this.t('map.zoom');
    this.value = document.createElement('span');
    this.value.className = 'map-zoom-val';
    this.el.append(label, this.value);
    this.update = () => { this.value.textContent = zoomText(map.getZoom()); };
    map.on('zoom', this.update);
    this.update();
    return this.el;
  }

  onRemove() {
    this.map.off('zoom', this.update);
    this.el.remove();
  }
}

// A map in el, with the zoom readout, zoom buttons and scale bottom-left and
// the credits bottom-right. Needs loadLibraries() resolved first.
export function createMap(el, { style, center, zoom, units = 'imperial', t = text } = {}) {
  const { maplibregl } = window;
  if (!maplibregl) throw new Error('loadLibraries() first');
  const map = new maplibregl.Map({
    container: el,
    style,
    center: center || DEFAULT_VIEW.center,
    zoom: zoom ?? DEFAULT_VIEW.zoom,
    attributionControl: false,
    locale: mapLocale(t),
  });
  // Added in this order, they stack top to bottom in the corner.
  map.addControl(new ZoomReadout(t), 'bottom-left');
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-left');
  map.addControl(new maplibregl.ScaleControl({ unit: scaleUnit(units), maxWidth: 120 }), 'bottom-left');
  // The OpenStreetMap credit is a licence term: always shown.
  map.addControl(new maplibregl.AttributionControl({ compact: false }), 'bottom-right');
  map.on('error', (e) => console.error('[map]', e?.error || e));
  // A panel may finish laying out after the map exists: keep the canvas its size.
  const resize = new ResizeObserver(() => map.resize());
  resize.observe(el);
  map.once('remove', () => resize.disconnect());
  return map;
}
