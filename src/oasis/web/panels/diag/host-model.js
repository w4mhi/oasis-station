// DIAG's HOST view, pure: words, colours and lamps for what /api/diag/host sends.

/** "Raspberry Pi 5 Model B Rev 1.1" -> "Pi 5 B 1.1"; another machine keeps its name. */
export function shortBoard(model) {
  if (!model) return null;
  return model.replace(/^Raspberry Pi/, 'Pi').replace(/ Model /, ' ').replace(/ Rev /, ' ');
}

/** MHz as GHz, one decimal ("2.4"). */
export const ghz = (mhz) => (mhz ? (mhz / 1000).toFixed(1) : null);

/** Lamps lit of `count`, for `n` of `of`; never past the row. */
export function lit(n, of, count) {
  if (!of || !(n > 0)) return 0;
  return Math.min(count, Math.max(1, Math.round(count * n / of)));
}

/** What the devices declare against what the ports may give: up, warn past 85 %, down past it all. */
export function budgetClass(declared, budget) {
  if (!budget) return 'plain';
  const pct = declared / budget;
  return pct > 1 ? 'down' : pct > 0.85 ? 'warn' : 'up';
}

export const FLAGS = ['under_voltage', 'freq_capped', 'throttled', 'soft_temp'];
export const FLAG_TEXT = { under_voltage: 'diag.host.flag.under_voltage', freq_capped: 'diag.host.flag.freq_capped',
  throttled: 'diag.host.flag.throttled', soft_temp: 'diag.host.flag.soft_temp' };
export const VOLT_TEXT = { supply: 'diag.host.volt.supply', core: 'diag.host.volt.core', sdram_c: 'diag.host.volt.sdram_c',
  sdram_i: 'diag.host.volt.sdram_i', sdram_p: 'diag.host.volt.sdram_p' };
export const PIN_TEXT = { i2c: 'diag.host.pin.i2c', spi: 'diag.host.pin.spi', uart: 'diag.host.pin.uart', bluetooth: 'diag.host.pin.bluetooth' };

/** One firmware flag: NOW red, SINCE BOOT amber, NO green; unknown dim. */
export function flagWord(flags, name) {
  if (!flags) return { cls: 'none', key: 'diag.host.flag.unknown' };
  if (flags.now[name]) return { cls: 'down', key: 'diag.host.flag.now' };
  if (flags.ever[name]) return { cls: 'warn', key: 'diag.host.flag.boot' };
  return { cls: 'up', key: 'diag.host.flag.no' };
}

/** The bar's POWER cell: the worst of the four. */
export function powerWord(power) {
  if (!power || !power.flags) return { cls: 'none', key: null };
  if (power.flags.now_any) return { cls: 'down', key: 'diag.host.flag.now' };
  if (power.flags.ever_any) return { cls: 'warn', key: 'diag.host.flag.boot' };
  return { cls: 'up', key: 'diag.host.power.ok' };
}

/** What OASIS does with a USB device or a sound card: {kind, services, cls}, or null when it is not one of OASIS's.
 *  devices and services are oasis-state's hardware.devices and hardware.services. */
export function oasisUse(item, devices, services) {
  if (!item.kind) return null;
  const dev = devices.find((d) => d.kind === item.kind && (d.identity ?? null) === (item.identity ?? null));
  const fed = dev ? services.filter((s) => s.feeder && s.feeder.device === dev.id).map((s) => s.id) : [];
  return { kind: item.kind, services: fed, cls: fed.length ? 'up' : 'none' };
}

/** An RTL-SDR's tuner chip as BENCH read it (librtlsdr's name, never judged); '' when never
 *  read, and for anything else. devices: hardware.devices. */
export function tunerText(item, devices, t) {
  if (item.kind !== 'rtl-sdr') return '';
  const dev = devices.find((d) => d.kind === item.kind && (d.identity ?? null) === (item.identity ?? null));
  return dev && dev.tuner ? t('diag.host.tuner', { tuner: dev.tuner }) : '';
}

/** The devices a USB tree holds, hubs included. */
export const usbCount = (usb) => (usb ? usb.buses.reduce((n, b) => n + b.devices.filter((d) => !d.hub).length, 0) : 0);

/** config.txt's lines as chips: the fan curve's twelve parameters are one. */
export function bootChips(boot) {
  if (!boot) return [];
  const fan = boot.params.filter((p) => p.startsWith('fan_temp'));
  return [...boot.overlays.map((o) => ({ text: o })), ...boot.params.filter((p) => !p.startsWith('fan_temp')).map((p) => ({ text: p })),
    ...(fan.length ? [{ key: 'diag.host.fan_curve', n: fan.length }] : [])];
}

export const DISK_TEXT = { nvme: 'diag.host.disk.nvme', sd: 'diag.host.disk.sd', emmc: 'diag.host.disk.emmc',
  usb: 'diag.host.disk.usb', ssd: 'diag.host.disk.ssd', hdd: 'diag.host.disk.hdd' };

/** Uptime as {key, vars}: days and hours, or hours and minutes. */
export function upWords(s) {
  if (s == null) return null;
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? { key: 'diag.host.up.days', vars: { d, h } } : { key: 'diag.host.up.hours', vars: { h, m } };
}

/** A partition's short name: "nvme0n1p2" under "nvme0n1" is "p2". */
export const partName = (disk, part) => (part.startsWith(disk) ? part.slice(disk.length) : part);
