import { t } from '/js/texts.js';
import { elapsed } from './model.js';

const $ = id => document.getElementById(id);

export async function connect({ map, wall, active, change, follow }) {
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = '/plugins/traffic/panel/panel.css';
  document.head.append(css);
  const { workspace } = await import('/plugins/traffic/workspace.js');
  const head = $('traffic-head');
  const bar = $('field');
  let picked, incident, view;
  function onTracked(tracking, now) {
    if (incident) return;
    $('n-tracked').textContent = tracking.rows.length + tracking.unheard.length;
    if (!wall) return;
    const rows = tracking.rows.map(r => {
      const row = document.createElement('button');
      row.className = 'sbtn nav';
      const age = now - r.heard_at;
      row.textContent = [r.call || r.key, elapsed(age), age >= 900 ? t('eoc.stale') : '',
        r.lat == null ? t('eoc.nofix') : '', r.emergency ? '⚠' : ''].filter(Boolean).join(' · ');
      row.onclick = () => view.locate(r.key);
      return row;
    });
    for (const pattern of tracking.unheard) {
      const row = document.createElement('span');
      row.textContent = pattern + ' · ' + t('eoc.nofix');
      rows.push(row);
    }
    $('wall-list').replaceChildren(...rows);
    $('total').textContent = rows.length;
  }
  view = await workspace({
    head, bar, box: $('map'), body: $('tr-list'), map, wall, incident: { active, title: t('eoc.incident') },
    onTracked,
    onPick(row) {
      picked = row;
      $('picked-call').textContent = row.call || row.key;
      change({ picked });
    },
    onView(local, mapping, trails) {
      incident = local;
      head.hidden = wall && local;
      $('team-title').textContent = t(wall && !local ? 'eoc.tracked' : 'eoc.teams');
      $('wall-list').hidden = !wall || local;
      $('tracking').hidden = wall && !local;
      $('roster').hidden = mapping || !local;
      for (const el of document.querySelectorAll('.incident-map')) el.hidden = !local || !mapping;
      change({ traffic: !local, trails, picked });
    },
  });
  if (!wall) {
    view.side($('station-side'));
    $('stations').hidden = false;
    $('stations').open = !active;
    $('join').onclick = () => follow(picked);
  }
  for (const button of head.querySelectorAll('.tr-win button')) {
    $('period').add(new Option(button.textContent, button.dataset.min));
  }
  bar.hidden = false;
  setInterval(view.list.render, 5000);
  return view;
}
