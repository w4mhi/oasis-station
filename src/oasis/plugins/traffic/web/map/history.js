import { trackOf } from './lines-model.js';

// Keep in-flight reads bounded even when a wildcard matches many stations.
export function histories(paint, read = async key => {
  const response = await fetch('/api/traffic/records?id=' + encodeURIComponent(key), { cache: 'no-store' });
  if (!response.ok) throw new Error();
  return (await response.json()).records;
}) {
  const cache = new Map();
  let active = 0, minutes, now;
  function draw() {
    const features = [];
    for (const item of cache.values()) {
      if (item.records) features.push(...trackOf(item.records, item.row, minutes, now).data.features);
    }
    paint({ type: 'FeatureCollection', features }, [...cache.values()].some(item => item.failed));
  }
  async function load(key, item) {
    active++;
    item.loading = true;
    try {
      const records = await read(key);
      item.records = records.concat(item.live.filter(p => p.t > (records.at(-1)?.t ?? 0))).slice(-5000);
      item.live = [];
    } catch {
      item.failed = true;
      item.retry = now + 30;
    } finally {
      active--;
      item.loading = false;
      if (cache.get(key) === item) draw();
      pump();
    }
  }
  function pump() {
    for (const [key, item] of cache) {
      if (active >= 4) break;
      if (!item.records && !item.loading && !(item.retry > now)) {
        item.failed = false;
        load(key, item);
      }
    }
  }
  return (rows, windowMinutes, time) => {
    minutes = windowMinutes;
    now = time;
    const keys = new Set(rows.map(row => row.key));
    for (const key of cache.keys()) if (!keys.has(key)) cache.delete(key);
    for (const row of rows) {
      const item = cache.get(row.key) || { live: [] };
      if (row.heard_at > (item.row?.heard_at ?? 0) && row.lat != null && row.lon != null) {
        const points = item.records || item.live;
        points.push({ lat: row.lat, lon: row.lon, t: row.heard_at });
        if (points.length > 5000) points.shift();
      }
      item.row = row;
      cache.set(row.key, item);
    }
    draw();
    pump();
  };
}
