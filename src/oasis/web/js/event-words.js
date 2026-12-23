// What an event says, in the station's language: SYSLOG's rows and the lines
// DIAG writes between a service's journal. Core topics are worded here; a
// plugin's event names its own text (data.syslog, a key in the plugin's
// language file, filled from the event's data), so core never learns a
// plugin's topics. devices: Map of id -> hardware.devices row, for names.

import { t, serviceName as svcWord } from '/js/texts.js';

// Why the reconciler stopped a service.
const WHY_TEXT = { no_device: 'syslog.why.no_device', stopped: 'syslog.why.stopped', safety: 'syslog.why.safety',
  paused: 'syslog.why.paused', waiting: 'syslog.why.waiting', renaming: 'syslog.why.renaming',
  updating: 'syslog.why.updating', not_installed: 'syslog.why.not_installed' };
// A service the reconciler looks after: a hardware service, Web SSH, or a plugin's own unit.
const BASE_NAMES = { webssh: 'layout.service.webssh' };
const serviceName = (d) => {
  if (!d.base) return svcWord(d.service);
  return t(BASE_NAMES[d.service] || `${d.service}.title`);
};
// oasis-safety's hazards and their readings (its events carry reason and value).
const SAFETY_REASON = { temp_c: 'safety.reason.temp_c', cpu_pct: 'safety.reason.cpu_pct', mem_pct: 'safety.reason.mem_pct',
  disk_pct: 'safety.reason.disk_pct', under_voltage: 'safety.reason.under_voltage', battery: 'safety.reason.battery',
  battery_floor: 'safety.reason.battery_floor' };
const BATTERY = new Set(['battery', 'battery_floor']);
function hazard(d) {
  const name = t(SAFETY_REASON[d.reason] || d.reason || '');
  if (typeof d.value !== 'number') return name;
  return `${name} ${d.reason === 'temp_c' ? t('safety.value.temp', { value: d.value.toFixed(1) })
    : BATTERY.has(d.reason) ? t('safety.value.volts', { value: d.value.toFixed(2) })
      : t('safety.value.pct', { value: Math.round(d.value) })}`;
}
// The battery's states, as SYSLOG says a change (oasis-safety's safety.battery_changed).
const BATTERY_STATE = { good: 'syslog.what.battery_good', charging: 'syslog.what.battery_charging',
  low: 'syslog.what.battery_low', critical: 'syslog.what.battery_critical', no_signal: 'syslog.what.battery_no_signal' };
// The cables a device is on (a Pluto: Ethernet, USB, or both).
const LINK_TEXT = { ethernet: 'hardware.link.ethernet', usb: 'hardware.link.usb' };
const linkNames = (links) => (links || []).map((l) => (LINK_TEXT[l] ? t(LINK_TEXT[l]) : l)).join(' + ');

// A device as the operator reads it, followed by what tells it apart: their
// own label; else the name it gives itself (a Bluetooth radio's); else its
// model's name; else its kind's.
export function deviceName(devices, id, d = {}) {
  const row = (devices && devices.get(id)) || {};
  if (d.label || row.label) return d.label || row.label;
  const kind = d.kind || row.kind;
  if (!kind) return id;
  const model = d.model || row.model;
  const own = d.name || (row.live && row.live.name);
  const name = own || (model ? t(`hardware.${kind}.model.${model}`) : t(`hardware.${kind}`));
  const who = d.identity ?? row.identity;
  return who ? `${name} ${who}` : name;
}

export function eventWords(env, devices) {
  const d = env.data || {};
  switch (env.topic) {
    case 'hardware.present':
      if (d.enabled_now) return t('syslog.what.present_enabled', { device: deviceName(devices, d.device, d) });
      if (d.info && d.info.enabled === false) return t('syslog.what.present_disabled', { device: deviceName(devices, d.device, d) });
      if (d.new) return t('syslog.what.present_new', { device: deviceName(devices, d.device, d) });
      return (d.info && (d.info.links || []).length)
        ? t('syslog.what.present_via', { device: deviceName(devices, d.device, d), links: linkNames(d.info.links) })
        : t('syslog.what.present', { device: deviceName(devices, d.device, d) });
    case 'hardware.links': return t('syslog.what.links', { device: deviceName(devices, d.device, d), links: linkNames(d.links) });
    case 'hardware.absent':
      return (d.feeds || []).length
        ? t('syslog.what.absent_feeding', { device: deviceName(devices, d.device, d),
          services: d.feeds.map((s) => svcWord(s)).join(', ') })
        : t('syslog.what.absent', { device: deviceName(devices, d.device, d) });
    case 'hardware.duplicate':
      return t('syslog.what.duplicate', { kind: t(`hardware.${d.kind}`), identity: d.identity, ports: (d.ports || []).join(', ') });
    case 'hardware.unknown': return t('syslog.what.unknown', { error: d.error });
    case 'hardware.assigned':
      return t('syslog.what.assigned', { device: deviceName(devices, d.device), service: svcWord(d.service) });
    case 'hardware.released':
      return t('syslog.what.released', { device: deviceName(devices, d.device), service: svcWord(d.service) });
    case 'hardware.intent':
      if (d.by) return t(d.running ? 'syslog.what.started_by' : 'syslog.what.stopped_by', { service: svcWord(d.service), by: d.by });
      return t(d.running ? 'syslog.what.started' : 'syslog.what.stopped', { service: svcWord(d.service) });
    case 'service.start':
      if (d.error) return t('syslog.what.service_not_started', { service: serviceName(d), error: d.error });
      if (d.why === 'settings') return t('syslog.what.service_settings', { service: serviceName(d) });
      if (d.why === 'silent' && !(d.attempt > 1)) return t('syslog.what.service_restart_silent', { service: serviceName(d) });
      return d.attempt > 1 ? t('syslog.what.service_retry', { service: serviceName(d), attempt: d.attempt })
        : t('syslog.what.service_start', { service: serviceName(d) });
    case 'service.stop':
      return t('syslog.what.service_stop', { service: serviceName(d), why: t(WHY_TEXT[d.why] || 'syslog.why.not_installed') });
    case 'service.failed':
      return d.error ? t('syslog.what.service_not_started', { service: serviceName(d), error: d.error })
        : t('syslog.what.service_failed', { service: serviceName(d), state: d.state || '' });
    case 'hardware.params':
      return t('syslog.what.params', { device: deviceName(devices, d.device),
        changes: Object.entries(d.changed || {}).map(([k, v]) => `${k} ${v}`).join(', ') });
    case 'service.recovered': return t('syslog.what.service_recovered', { service: serviceName(d) });
    case 'service.restart': return t('syslog.what.service_restart', { service: serviceName(d) });
    case 'access.unlocked': return t('syslog.what.access_unlocked', { address: d.address || '?' });
    case 'access.locked': return t('syslog.what.access_locked', { address: d.address || '?' });
    case 'access.device_requested': return t('syslog.what.access_device_requested', { name: d.name || '?', address: d.address || '?' });
    case 'access.device_approved': return t('syslog.what.access_device_approved', { name: d.name || '?' });
    case 'access.device_refused': return t('syslog.what.access_device_refused', { name: d.name || '?' });
    case 'access.device_deleted': return t('syslog.what.access_device_deleted', { name: d.name || '?' });
    case 'access.devices_deleted': return t('syslog.what.access_devices_deleted', { n: d.n ?? 0 });
    case 'access.refused': return t('syslog.what.access_refused', { address: d.address || '?', route: d.route || '' });
    case 'access.pin_wrong':
      return d.wait_s ? t('syslog.what.access_pin_wait', { address: d.address || '?', s: d.wait_s })
        : t('syslog.what.access_pin_wrong', { address: d.address || '?' });
    case 'state.updates_changed': return (d.features || []).length
      ? t('syslog.what.updates', { names: d.features.map((f) => t(`${f}.title`)).join(', ') }) : t('syslog.what.updates_none');
    case 'state.reboot_needed': return t('syslog.what.reboot_needed', { feature_text: `${d.feature}.title` });
    case 'state.reboot': return t('syslog.what.reboot');
    case 'safety.armed':
      if (BATTERY.has(d.reason)) {
        return t(d.again ? 'syslog.what.battery_armed_again' : 'syslog.what.battery_armed', { what: hazard(d), n: d.seconds });
      }
      return t(d.again ? 'syslog.what.safety_armed_again' : 'syslog.what.safety_armed', { what: hazard(d), n: d.seconds });
    case 'safety.tripped':
      if (BATTERY.has(d.reason)) return t(d.hard ? 'syslog.what.battery_floor' : 'syslog.what.battery_tripped', { what: hazard(d) });
      return t(d.hard ? 'syslog.what.safety_tripped_hard' : 'syslog.what.safety_tripped', { what: hazard(d) });
    case 'safety.shutdown':
      return d.error ? t('syslog.what.shutdown_failed', { what: hazard(d), error: d.error }) : t('syslog.what.shutdown', { what: hazard(d) });
    case 'safety.battery_changed':
      return t(BATTERY_STATE[d.state] || 'syslog.what.battery_good',
        { volts: typeof d.volts === 'number' ? t('safety.value.volts', { value: d.volts.toFixed(2) }) : '' });
    case 'safety.battery_clock':
      return t({ swap: 'syslog.what.battery_clock_swap', operator: 'syslog.what.battery_clock_operator',
        set: 'syslog.what.battery_clock_set' }[d.why] || 'syslog.what.battery_clock_first',
      { by: d.by, when: typeof d.since === 'number' ? new Date(d.since * 1000).toLocaleString() : '' });
    case 'safety.cancelled': return t('syslog.what.safety_cancelled', { what: hazard(d), by: d.by, n: d.seconds });
    case 'safety.recovered': return t('syslog.what.safety_recovered', { what: hazard(d) });
    case 'safety.cleared': return t('syslog.what.safety_cleared', { what: hazard(d) });
    case 'safety.stopped': {
      const names = (d.services || []).map((s) => svcWord(s)).join(', ');
      return d.error ? t('syslog.what.safety_stopped_failed', { services: names, error: d.error })
        : t('syslog.what.safety_stopped', { services: names });
    }
    case 'safety.warning': return t('syslog.what.safety_warning', { what: hazard(d) });
    case 'safety.warning_over': return t('syslog.what.safety_warning_over', { what: hazard(d) });
    case 'state.client':
      return d.connected ? t('syslog.what.connected', { name: d.name }) : t('syslog.what.disconnected', { name: d.name });
    default:
      // A plugin's event: its own words, or its topic when it named none.
      return typeof d.syslog === 'string' ? t(d.syslog, d) : env.topic;
  }
}
