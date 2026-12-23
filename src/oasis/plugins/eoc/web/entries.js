import { t } from '/js/texts.js';

export const labels = {
  follow: 'eoc.follow', unfollow: 'eoc.unfollow',
  remove_team: 'eoc.remove_team',
  overlay: 'eoc.overlay', assign: 'eoc.assign', remove: 'eoc.remove', move: 'eoc.move',
  queued: 'eoc.status.queued',
  tx_submitted: 'eoc.status.tx_submitted',
  sent_rf: 'eoc.status.sent_rf',
  sent_is: 'eoc.status.sent_is',
  awaiting_ack: 'eoc.status.awaiting_ack',
  acked: 'eoc.status.acked',
  rejected: 'eoc.status.rejected',
  timeout: 'eoc.status.timeout',
  failed: 'eoc.status.failed',
  unknown: 'eoc.status.unknown',

  link: 'eoc.link', unlink: 'eoc.unlink', direct: 'eoc.direct', reply: 'eoc.reply', delivery: 'eoc.delivery',
  start: 'eoc.start', note: 'eoc.note', message: 'eoc.msg', watch: 'eoc.watch', ack: 'eoc.ack',
  place: 'eoc.place', team: 'eoc.team', route: 'eoc.route', site: 'eoc.site', free: 'eoc.free', voice: 'eoc.voice',
  icp: 'eoc.icp', staging: 'eoc.staging', aid: 'eoc.aid', shelter: 'eoc.shelter',
  roadblock: 'eoc.roadblock', flood: 'eoc.flood', fire: 'eoc.fire',
};
export const utc = seconds => new Date(seconds * 1000).toISOString().slice(11, 19);

export function describe(e) {
  const until = e.duration ? e.at + e.duration : e.until;
  return [e.overlay, e.zone, until ? t('eoc.until') + ' ' + new Date(until * 1000).toISOString() : '', e.team, e.call, e.status ? t(labels[e.status] || 'eoc.status.unknown') : '', e.kind === 'place' ? t(labels[e.type]) : '', e.text,
    e.lat == null ? '' : e.lat + ', ' + e.lon].filter(Boolean).join(' · ');
}
