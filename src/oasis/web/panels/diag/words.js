// DIAG's keys, by what the server sends (an owner, a gate, an answer, a
// verdict, a file's state): written out so every key is named where it is used.

export const OWNER_TEXT = { service: 'diag.owner.service', system: 'diag.owner.system', operator: 'diag.owner.operator',
  running: 'diag.owner.running', nothing: 'diag.owner.nothing' };
// The list's sections and the bar's counts: the service's own is a fault there
// (SERVICE over the SERVICES delimiter read as one word twice).
export const SECTION_TEXT = { ...OWNER_TEXT, service: 'diag.section.fault' };
// The delimiters inside a section of the list.
export const KIND_TEXT = { service: 'diag.kind.service', base: 'diag.kind.base', core: 'diag.kind.core' };
export const LEAD_TEXT = { service: 'diag.lead.service', system: 'diag.lead.system', operator: 'diag.lead.operator',
  running: 'diag.lead.running', nothing: 'diag.lead.nothing' };
export const GROUP_TEXT = { setup: 'diag.group.setup', hardware: 'diag.group.hardware', operator: 'diag.owner.operator',
  system: 'diag.owner.system', service: 'diag.owner.service' };
export const GATE_TEXT = { installed: 'diag.gate.installed', connected: 'diag.gate.connected', present: 'diag.gate.present',
  operator: 'diag.gate.operator', safety: 'diag.gate.safety', with: 'diag.gate.with', human: 'diag.gate.human', units: 'diag.gate.units',
  data: 'diag.gate.data' };
export const ANSWER_TEXT = { yes: 'diag.answer.yes', no: 'diag.answer.no', wait: 'diag.answer.wait', skip: 'diag.answer.skip',
  off: 'diag.answer.off' };
// The sentence under the gates; down and a safety hold are worded from the units and the ladder.
export const SAY_TEXT = { not_installed: 'diag.say.not_installed', no_device: 'diag.say.no_device', absent: 'diag.say.absent',
  busy: 'diag.say.busy', presence_unknown: 'diag.say.presence_unknown', stopped: 'diag.say.stopped',
  safety: 'diag.say.safety', paused: 'diag.say.paused', waiting: 'diag.say.waiting', down: 'diag.short.down', units_unknown: 'diag.say.units_unknown',
  silent: 'diag.say.silent', running: 'diag.say.running' };
// The line under a row's name in the list.
export const SHORT_TEXT = { not_installed: 'diag.short.not_installed', no_device: 'diag.short.no_device',
  absent: 'diag.short.absent', busy: 'diag.short.busy', presence_unknown: 'diag.short.unknown',
  stopped: 'diag.short.stopped', safety: 'diag.short.safety', paused: 'diag.short.paused', waiting: 'diag.short.waiting', down: 'diag.short.down',
  units_unknown: 'diag.short.unknown', silent: 'diag.short.silent' };
export const DEVICE_TEXT = { present: 'diag.device.present', absent: 'diag.device.absent', unknown: 'diag.device.unknown' };
export const FILE_TEXT = { as_started: 'diag.file.as_started', changed: 'diag.file.changed', missing: 'diag.file.missing',
  unreadable: 'diag.file.unreadable', differs: 'diag.file.differs', as_generated: 'diag.file.as_generated' };
export const HANDED_TEXT = { device: 'diag.handed.device', station: 'diag.handed.station' };

// The STATION view. A finding's word (the tally's) and what to do about it.
export const FOUND_TAG = { missing: 'diag.tally.missing', altered: 'diag.tally.altered', extra: 'diag.tally.extra' };
export const FOUND_TEXT = { missing: 'diag.found.missing', altered: 'diag.found.altered', extra: 'diag.found.extra' };
// STORAGE's rows core names itself; a feature's folder takes the feature's title.
export const STORAGE_TEXT = {
  own: { maps: 'diag.storage.row.maps', user: 'diag.storage.row.user', downloads: 'diag.storage.row.downloads',
    'state.db': 'diag.storage.row.state_db', 'installer-queue': 'diag.storage.row.installer_queue',
    small: 'diag.storage.row.small' },
  beside: { backup: 'diag.storage.row.backup', bundle: 'diag.storage.row.bundle', offline: 'diag.storage.row.offline',
    user: 'diag.storage.row.stick_user', downloads: 'diag.storage.row.build_cache', 'data.old': 'diag.storage.row.data_old',
    oasis: 'diag.storage.row.oasis', rest: 'diag.storage.row.rest' } };
export const PART_TEXT = { recordings: 'diag.storage.part.recordings', cache: 'diag.storage.part.cache',
  db: 'diag.storage.part.db', graywolf: 'diag.storage.part.graywolf', mailbox: 'diag.storage.part.mailbox' };
export const REPORT_TEXT = { services: ['diag.report.part.services', 'diag.report.part.services.d'],
  journals: ['diag.report.part.journals', 'diag.report.part.journals.d'],
  events: ['diag.report.part.events', 'diag.report.part.events.d'],
  settings: ['diag.report.part.settings', 'diag.report.part.settings.d'],
  verify: ['diag.report.part.verify', 'diag.report.part.verify.d'],
  storage: ['diag.report.part.storage', 'diag.report.part.storage.d'],
  host: ['diag.report.part.host', 'diag.report.part.host.d'] };
