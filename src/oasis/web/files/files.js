// The file browser: the operator's own files, one named root at a time.
//
// ?root=manuals (Library > Radio Manuals), ?root=forms, ?root=chirp,
// ?root=radio-cards; no root lists the roots. &path= is the folder inside the
// root. Only /api/files is used, and the server refuses anything outside a root.

import { formatDate, has, ready as textsReady, t } from '/js/texts.js';

const ROOTS = {
  manuals: 'files.root.manuals',
  forms: 'files.root.forms',
  chirp: 'files.root.chirp',
  'radio-cards': 'files.root.radio_cards',
  overlays: 'files.root.overlays',
  reports: 'files.root.reports',
};
// A feature's area named after it (satellites) is named in its language file, <root>.files.root; another by its folder.
const rootName = (key) => (ROOTS[key] ? t(ROOTS[key]) : has(`${key}.files.root`) ? t(`${key}.files.root`) : key);

const params = new URLSearchParams(location.search);
const root = params.get('root') || '';
const $ = (id) => document.getElementById(id);

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

function fmtSize(bytes) {
  if (bytes == null) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1048576).toFixed(1)} MB`;
}

const fmtDate = (ts) => formatDate(new Date(ts * 1000), { year: 'numeric', month: 'short', day: 'numeric' });

// Inline SVG in currentColor, not emoji: the Pi has no emoji font.
const SVG = {
  folder: '<path d="M1.5 3.5h4l1.5 2h7.5v8h-13z"/>',
  up: '<path d="M8 13V3.5"/><path d="M4 7.5L8 3.5l4 4"/>',
  file: '<path d="M3.5 1.5h6l3 3v10h-9z"/><path d="M9.5 1.5v3h3"/>',
  image: '<rect x="1.5" y="2.5" width="13" height="11" rx="1"/><circle cx="5.5" cy="6" r="1.2"/><path d="M2 11.5l3.5-3 3 2.5 2.5-2 3 3"/>',
  audio: '<path d="M9.5 2.5v8"/><circle cx="7" cy="11" r="2.2"/><path d="M9.5 2.5l4 1.2v2.2l-4-1.2z"/>',
  video: '<rect x="1.5" y="3.5" width="9" height="9" rx="1"/><path d="M10.5 7l4-2.5v7l-4-2.5z"/>',
  archive: '<rect x="2.5" y="2.5" width="11" height="11" rx="1"/><path d="M7 2.5v3M9 5.5v3M7 8.5v3"/>',
  web: '<circle cx="8" cy="8" r="6"/><path d="M2 8h12M8 2c2 2.2 2 9.8 0 12M8 2C6 4.2 6 11.8 8 14"/>',
  text: '<path d="M3.5 1.5h6l3 3v10h-9z"/><path d="M5.5 7.5h5M5.5 10h5"/>',
  data: '<path d="M3.5 1.5h6l3 3v10h-9z"/><path d="M5.5 11.5v-2M8 11.5v-4M10.5 11.5v-3"/>',
};
const icon = (key) => '<svg viewBox="0 0 16 16" width="16" height="16" fill="none" '
  + 'stroke="currentColor" stroke-width="1.3" stroke-linecap="round" '
  + `stroke-linejoin="round" aria-hidden="true">${SVG[key] || SVG.file}</svg>`;
const EXT_ICON = {
  pdf: 'text', png: 'image', jpg: 'image', jpeg: 'image', gif: 'image', svg: 'image',
  mp3: 'audio', wav: 'audio', ogg: 'audio', mp4: 'video', avi: 'video', mkv: 'video',
  zip: 'archive', gz: 'archive', tar: 'archive', html: 'web', htm: 'web',
  txt: 'text', md: 'text', csv: 'data', json: 'data', xml: 'data',
};
const fileIcon = (name) => icon(EXT_ICON[name.split('.').pop().toLowerCase()] || 'file');

function listRoots() {
  $('page-sub').textContent = t('files.roots.sub');
  $('status').textContent = '';
  $('entry-list').innerHTML = Object.keys(ROOTS).map((key) => '<li class="entry-dir">'
    + `<span class="entry-icon">${icon('folder')}</span>`
    + `<span class="entry-name"><a href="/files/?root=${key}">${esc(rootName(key))}</a></span></li>`).join('');
}

function breadcrumb(path) {
  let built = '';
  let html = `<a href="#" data-nav="">${icon('folder')} ${esc(rootName(root))}</a>`;
  path.split('/').filter(Boolean).forEach((part) => {
    built = built ? `${built}/${part}` : part;
    html += `<span>›</span><a href="#" data-nav="${esc(built)}">${esc(part)}</a>`;
  });
  $('breadcrumb').innerHTML = html;
}

function entryHtml(e, path) {
  const entryPath = path ? `${path}/${e.name}` : e.name;
  if (e.type === 'dir') {
    return `<li class="entry-dir" data-name="${esc(e.name)}"><span class="entry-icon">${icon('folder')}</span>`
      + `<span class="entry-name"><a href="#" data-nav="${esc(entryPath)}">${esc(e.name)}/</a></span>`
      + '<span class="entry-meta"></span></li>';
  }
  const href = `/api/files/get?root=${encodeURIComponent(root)}&path=${encodeURIComponent(entryPath)}`;
  return `<li data-name="${esc(e.name)}"><span class="entry-icon">${fileIcon(e.name)}</span>`
    + `<span class="entry-name"><a href="${href}" target="_blank" rel="noopener">${esc(e.name)}</a></span>`
    + `<span class="entry-meta">${fmtSize(e.size)} · ${fmtDate(e.modified)}</span></li>`;
}

async function load(path) {
  history.replaceState(null, '', `/files/?root=${encodeURIComponent(root)}${path ? `&path=${encodeURIComponent(path)}` : ''}`);
  $('page-title').textContent = rootName(root);
  $('page-sub').textContent = path || t('files.browse.sub');
  document.title = t('files.root.title', { name: rootName(root) });
  breadcrumb(path);
  $('status').textContent = t('files.status.loading');
  const list = $('entry-list');
  list.innerHTML = '';
  let data;
  try {
    const r = await fetch(`/api/files/browse?root=${encodeURIComponent(root)}&path=${encodeURIComponent(path)}`);
    data = await r.json();
  } catch (_) {
    $('status').textContent = t('files.status.failed');
    return;
  }
  if (!data.ok) { $('status').textContent = data.error; return; }
  $('status').textContent = '';
  let html = '';
  if (path) {
    const parent = path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '';
    html += `<li><span class="entry-icon">${icon('up')}</span>`
      + `<span class="entry-name"><a href="#" data-nav="${esc(parent)}">.. (up)</a></span></li>`;
  }
  if (!data.entries.length && !path) html += `<li><span style="color:var(--text-dim)">${esc(t('files.empty'))}</span></li>`;
  html += data.entries.map((e) => entryHtml(e, path)).join('');
  list.innerHTML = html;
  const filterRow = $('filterRow');
  filterRow.style.display = data.entries.length > 5 ? 'flex' : 'none';
  $('filterInput').value = '';
  $('filterClear').style.display = 'none';
}

function applyFilter() {
  const q = $('filterInput').value.trim().toLowerCase();
  $('filterClear').style.display = q ? 'block' : 'none';
  document.querySelectorAll('#entry-list li[data-name]').forEach((li) => {
    li.style.display = (!q || li.dataset.name.toLowerCase().includes(q)) ? '' : 'none';
  });
}

// One delegated listener for every in-page navigation link.
document.addEventListener('click', (ev) => {
  const a = ev.target.closest('a[data-nav]');
  if (!a) return;
  ev.preventDefault();
  load(a.dataset.nav);
});
$('filterInput').addEventListener('input', applyFilter);
$('filterClear').addEventListener('click', () => {
  $('filterInput').value = '';
  applyFilter();
  $('filterInput').focus();
});

textsReady().then(() => { if (ROOTS[root]) load(params.get('path') || ''); else listRoots(); });
