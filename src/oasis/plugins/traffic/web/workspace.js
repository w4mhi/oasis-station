import { apply, t } from '/js/texts.js';
import { traffic } from './bus.js';
import { createStore } from './list/store.js';
import { createList } from './list/list.js';
import { loadPlace } from './list/format.js';
import { cell } from './list/parts.js';
import { fieldMap, layers } from './map/field.js';
import { createScope } from './panel/scope.js';
import { createTracked } from './panel/tracked.js';

export async function workspace({ head, body, box, bar, map, incident, records, wall = false, onPick, onView, onTracked }) {
  await loadPlace();
  const store = createStore(traffic);
  let field, loading, scope, tracked, selected, list;
  let mapping = wall || !!incident, local = !!incident && incident.active, mode = incident || wall ? 'all' : 'selected';
  bar.innerHTML = '<label><select data-aria-label="traffic.field.trails">'
    + '<option value="off" data-text="traffic.field.off"></option>'
    + '<option value="selected" data-text="traffic.field.selected"></option>'
    + '<option value="all" data-text="traffic.field.all"></option></select></label>'
    + '<span class="tr-focus"></span><span role="status"></span>';
  apply(bar);
  let listButton, mapButton;
  const trails = bar.querySelector('select');
  trails.value = mode;
  const status = bar.querySelector('[role=status]');
  const focus = bar.querySelector('.tr-focus');
  function pick(key, center = false) {
    const row = store.rows.get(key);
    if (!row) return;
    selected = key;
    focus.textContent = row.call || key;
    if (center) field?.focus(row);
    onPick?.(row);
    list.render();
  }
  function attach() {
    if (loading) return;
    loading = (map || fieldMap(box)).then(m => layers(m, pick, status)).then(result => {
      field = result;
      field.focus(store.rows.get(selected));
      list.render();
    }).catch(() => { status.textContent = t('traffic.map.failed'); });
  }
  function show(next, isIncident = local) {
    mapping = next;
    local = isIncident;
    listButton?.setAttribute('aria-pressed', String(!mapping));
    mapButton?.setAttribute('aria-pressed', String(mapping));
    bar.querySelector('label').hidden = !mapping;
    head.classList.toggle('tr-local', local);
    focus.hidden = local;
    body.hidden = mapping || local;
    box.hidden = !mapping;
    onView?.(local, mapping, mode);
    if (mapping) attach();
    list.setVisible(!body.hidden);
  }
  list = createList({ head, body, store, visible: !mapping,
    readOnly: wall,
    onView: name => show(mapping, name === 'incident'),
    onRow: key => records ? records(key) : pick(key),
    onShown(rows, now, minutes, alone, tracking) {
      scope?.draw(rows, now, alone, tracking.rows);
      tracked?.draw(tracking, now);
      onTracked?.(tracking, now);
      if (!field) return;
      const marked = alone || local || !mapping ? [] : tracking.rows;
      const shown = local || !mapping ? [] : [...new Set([...rows, ...marked])];
      field.draw(shown, now, minutes, marked, mode, selected);
    } });
  // In the list's bar: LIST | MAP after HEARD IN, WALL last (HELP goes after it).
  if (!wall) {
    head.querySelector('.tr-win').closest('.tr-cell').insertAdjacentHTML('afterend',
      cell('data-text="traffic.bar.view"', '<span class="seg con-seg tr-switch" role="group">'
        + '<button type="button" data-text="traffic.field.list"></button>'
        + '<button type="button" data-text="traffic.field.map"></button></span>'));
    if (!incident) {
      head.querySelector('.tr-bar').insertAdjacentHTML('beforeend', '<div class="tr-cell con-cell">'
        + '<div class="con-cell-l" aria-hidden="true">&nbsp;</div><div class="con-cell-v con-cell-ctl">'
        + '<a class="sbtn nav" href="/?display=traffic&amp;listen" target="_blank" rel="noopener" data-text="traffic.wall"></a></div></div>');
    }
    apply(head);
    [listButton, mapButton] = head.querySelectorAll('.tr-switch button');
    listButton.onclick = () => show(false);
    mapButton.onclick = () => {
      show(true);
      if (!local) field?.focus(store.rows.get(selected));
    };
  }
  const views = head.querySelector('.tr-view');
  if (incident && !wall) {
    const button = document.createElement('button');
    button.dataset.view = 'incident';
    button.textContent = incident.title;
    views.append(button);
  }
  function reset(active) {
    list.setView(active ? 'incident' : 'tracked');
  }
  trails.onchange = () => { mode = trails.value; show(mapping); };
  if (incident) reset(local);
  else if (wall) reset(false);
  else show(false);
  return {
    store, list, reset,
    locate(key) { show(true, false); pick(key, true); },
    participants() {
      mapping = true;
      reset(true);
    },
    side(el) {
      if (wall) return;
      const choose = key => {
        if (records && !mapping) return records(key);
        if (local) reset(false);
        show(true, false);
        pick(key, true);
      };
      scope = createScope(el, { onPick: choose });
      tracked = createTracked(el, { onPick: choose });
      apply(el);
      list.render();
    },
  };
}
