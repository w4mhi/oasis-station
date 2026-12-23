// What the operator calls a device and a port, the same on every surface
// (STATION, the masthead, WINLINK's path): the name they gave it, else its
// model, else its kind, after what a setting names on it (a DigiRig's radio:
// Icom IC-7000 · Digirig). A board's part is named under its board: DRAWS HAT
// Left (channel 0); a part with one port by its own name: DRAWS GPS.

import { has, t } from '/js/texts.js';

export function deviceName(row) {
  if (row.label) return row.label;
  const own = row.model ? t(`hardware.${row.kind}.model.${row.model}`) : t(`hardware.${row.kind}`);
  return [...(row.names || []), own].join(' · ');
}

// rows: hardware.devices; feeder: {device, port}.
export function feederName(rows, feeder) {
  const row = rows.find((r) => r.id === feeder.device);
  if (!row) return feeder.device;
  const portKey = `hardware.${row.kind}.port.${feeder.port}`;
  const parent = row.parent ? rows.find((r) => r.id === row.parent) : null;
  if (parent) return has(portKey) ? `${deviceName(parent)} ${t(portKey)}` : deviceName(row);
  return has(portKey) ? `${deviceName(row)} ${t(portKey)}` : deviceName(row);
}
