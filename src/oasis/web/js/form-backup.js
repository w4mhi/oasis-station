/*
 * form-backup.js — "save to server" client helper for OASIS forms + net log.
 *
 * Backs the server-side form store (POST /api/forms/save, GET /api/forms/list,
 * GET /api/forms/file), which keeps files in data/user/forms/<kind>/. Forms and
 * the net log otherwise live only in browser localStorage; this lets an operator
 * persist a snapshot onto the station so a cleared cache or a swapped tablet does
 * not lose operational records.
 *
 * Self-contained: the restore picker and the toast inject their own inline-styled
 * DOM, so any page can wire save/restore with a few lines and no extra CSS. An ES
 * module; the pure helpers (stamp/slug/filenameFor) are testable under node --test.
 */
// ── Pure helpers (node-testable) ───────────────────────────────────────────
import { t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import { keepWidest } from '/js/widest.js';

function stamp(d) {
  d = d || new Date();
  var z = function (n) { return String(n).padStart(2, '0'); };
  return '' + d.getFullYear() + z(d.getMonth() + 1) + z(d.getDate()) +
    '-' + z(d.getHours()) + z(d.getMinutes());
}
function slug(s, fallback) {
  s = (s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40);
  return s || (fallback || 'snapshot');
}
function filenameFor(kind, label) {
  return kind + '-' + slug(label, 'snapshot') + '-' + stamp() + '.json';
}
function _esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}
function _kb(bytes) {
  if (bytes == null) return '';
  return bytes < 1024 ? bytes + ' B' : (bytes / 1024).toFixed(1) + ' KB';
}
function _when(mtime) {
  if (!mtime) return '';
  var d = new Date(mtime * 1000);
  if (isNaN(d)) return '';
  var z = function (n) { return String(n).padStart(2, '0'); };
  return d.getFullYear() + '-' + z(d.getMonth() + 1) + '-' + z(d.getDate()) +
    ' ' + z(d.getHours()) + ':' + z(d.getMinutes());
}

// ── Server calls ───────────────────────────────────────────────────────────
// Every call below reads the response body on EVERY path, ok or not. An unread
// fetch() body pins a 2 MiB /dev/shm data pipe until Chromium collects the
// Response, and on a form left open through an incident that is as good as
// forever -- the same leak that cost a kiosk ~500 MB/h once already. Reading is
// what drains the pipe, so the throw-on-failure paths drain first and throw
// after; whether the parse succeeded is beside the point.
async function save(kind, filename, contentStr) {
  var res = await fetch('/api/forms/save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
    body: JSON.stringify({ kind: kind, filename: filename, content: contentStr })
  });
  var j = await res.json().catch(function () { return {}; });
  if (!res.ok || !j.ok) throw new Error(j.error || ('HTTP ' + res.status));
  return j; // { ok, saved }
}
// ext: 'json' (default, form snapshots) or 'csv' (exports). Both live in the
// same designated folder; the extension is what separates the two pickers.
async function list(kind, ext) {
  var url = '/api/forms/list?kind=' + encodeURIComponent(kind) +
    (ext ? '&ext=' + encodeURIComponent(ext) : '');
  var res = await fetch(url, { cache: 'no-store' });
  var j = await res.json().catch(function () { return {}; });
  if (!res.ok || !j.ok) throw new Error(j.error || ('HTTP ' + res.status));
  return j.files || [];
}
function _savedUrl(kind, name) {
  return '/api/forms/file?kind=' + encodeURIComponent(kind) + '&name=' + encodeURIComponent(name);
}
async function load(kind, name) {
  var res = await fetch(_savedUrl(kind, name), { cache: 'no-store' });
  if (!res.ok) { await res.text().catch(function () {}); throw new Error('HTTP ' + res.status); }
  return await res.json();
}
// Raw-text sibling of load(), for the CSV exports the JSON parser would choke on.
async function loadText(kind, name) {
  var res = await fetch(_savedUrl(kind, name), { cache: 'no-store' });
  if (!res.ok) { await res.text().catch(function () {}); throw new Error('HTTP ' + res.status); }
  return await res.text();
}
// Directory listing inside one of the operator's file roots (data/user/<root>).
// The server refuses anything outside the root.
async function browse(root, path) {
  var res = await fetch('/api/files/browse?root=' + encodeURIComponent(root) +
    '&path=' + encodeURIComponent(path || ''), { cache: 'no-store' });
  var j = await res.json().catch(function () { return {}; });
  if (!res.ok || !j.ok) throw new Error(j.error || ('HTTP ' + res.status));
  return j;
}
// Fetch a file from one of the operator's file roots as text.
async function readTree(root, path) {
  var res = await fetch('/api/files/get?root=' + encodeURIComponent(root) +
    '&path=' + encodeURIComponent(path || ''), { cache: 'no-store' });
  if (!res.ok) { await res.text().catch(function () {}); throw new Error('HTTP ' + res.status); }
  return await res.text();
}

// ── Self-contained toast ───────────────────────────────────────────────────
function toast(msg, isErr) {
  var el = document.createElement('div');
  el.textContent = msg;
  el.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);' +
    'z-index:100000;padding:9px 16px;border-radius:6px;font:var(--fs-base,14px) var(--mono,monospace);' +
    'color:#fff;box-shadow:0 4px 16px rgba(0,0,0,.4);max-width:80vw;' +
    'background:' + (isErr ? 'var(--red,#c0392b)' : 'var(--green,#2f9e44)') + ';';
  document.body.appendChild(el);
  setTimeout(function () { el.remove(); }, isErr ? 6000 : 3500);
}

// ── Shared overlay shell ───────────────────────────────────────────────────
// Returns { close, listEl, footEl }. Every picker in this file is this shell
// plus a body renderer, so the pages need no CSS of their own.
var _ROW = 'display:flex;width:100%;text-align:left;gap:10px;align-items:baseline;' +
  'background:none;border:0;border-bottom:1px solid var(--border-dim,rgba(255,255,255,.06));' +
  'color:inherit;padding:9px 8px;cursor:pointer;font:inherit;';
var _DIM = 'color:var(--text-dim,#8b949e);white-space:nowrap;';

function _shell(title) {
  var ov = document.createElement('div');
  ov.style.cssText = 'position:fixed;inset:0;z-index:99999;background:rgba(0,0,0,.6);' +
    'display:flex;align-items:center;justify-content:center;';
  var box = document.createElement('div');
  box.style.cssText = 'background:var(--panel,#161b22);color:var(--text,#e6edf3);' +
    'border:1px solid var(--border,#30363d);border-radius:8px;width:min(560px,92vw);' +
    'max-height:80vh;display:flex;flex-direction:column;box-shadow:0 10px 40px rgba(0,0,0,.5);' +
    'font:var(--fs-base,14px) var(--mono,monospace);';
  box.innerHTML =
    '<div style="padding:12px 16px;border-bottom:1px solid var(--border,#30363d);' +
    'display:flex;align-items:center;gap:8px;"><strong data-fb-title style="flex:1;">' +
    _esc(title) + '</strong>' +
    '<button data-fb-close style="background:none;border:1px solid var(--border,#30363d);' +
    'color:inherit;border-radius:5px;padding:2px 9px;cursor:pointer;">✕</button></div>' +
    '<div data-fb-list style="overflow-y:auto;padding:8px;flex:1;">' + _esc(t('forms.picker.loading')) + '</div>' +
    '<div data-fb-foot style="padding:10px 12px;border-top:1px solid var(--border,#30363d);' +
    'display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end;"></div>';
  ov.appendChild(box);
  document.body.appendChild(ov);
  var close = function () { ov.remove(); };
  ov.addEventListener('click', function (e) { if (e.target === ov) close(); });
  box.querySelector('[data-fb-close]').addEventListener('click', close);
  return {
    close: close,
    listEl: box.querySelector('[data-fb-list]'),
    footEl: box.querySelector('[data-fb-foot]'),
    titleEl: box.querySelector('[data-fb-title]')
  };
}

// Adds a footer button. Pages use this to hang "Browse local files…" beside
// the server list without owning any markup.
function _footBtn(footEl, label, fn) {
  var b = document.createElement('button');
  b.type = 'button';
  b.className = 'sbtn nav';      // the button rules in css/common.css
  b.textContent = label;
  b.addEventListener('click', fn);
  footEl.appendChild(b);
  return b;
}

// ── Load / import picker (the kind's designated folder) ───────────────────
// opts: { title, ext, emptyText, actions:[{label, onClick(close)}] }
function openPicker(kind, onLoad, opts) {
  opts = opts || {};
  var sh = _shell(opts.title || t('forms.picker.title'));
  (opts.actions || []).forEach(function (a) {
    _footBtn(sh.footEl, a.label, function () { a.onClick(sh.close); });
  });
  list(kind, opts.ext).then(function (files) {
    if (!files.length) {
      sh.listEl.innerHTML = '<div style="padding:14px;color:var(--text-dim,#8b949e);">' +
        _esc(opts.emptyText || t('forms.picker.empty')) +
        '</div>';
      return;
    }
    sh.listEl.innerHTML = '';
    files.forEach(function (f) {
      var row = document.createElement('button');
      row.style.cssText = _ROW;
      row.onmouseenter = function () { row.style.background = 'var(--panel-2,rgba(255,255,255,.05))'; };
      row.onmouseleave = function () { row.style.background = 'none'; };
      row.innerHTML = '<span style="flex:1;word-break:break-all;">' + _esc(f.name) + '</span>' +
        '<span style="' + _DIM + '">' +
        _esc([_when(f.mtime), _kb(f.size)].filter(Boolean).join(' · ')) + '</span>';
      row.onclick = function () { sh.close(); onLoad(f.name); };
      sh.listEl.appendChild(row);
    });
  }).catch(function (err) {
    sh.listEl.innerHTML = '<div style="padding:14px;color:var(--red,#f85149);">' +
      _esc(t('forms.picker.list_failed', { error: err.message })) + '</div>';
  });
  return sh;
}

// ── Device (server) tree browser ───────────────────────────────────────────
// Navigates one of the operator's file roots and hands back the picked file's
// path inside it. opts: { root, title, start, accept (e.g. '.csv'), actions }
function openBrowser(onPick, opts) {
  opts = opts || {};
  var accept = (opts.accept || '').toLowerCase();
  var sh = _shell(opts.title || t('forms.browser.title'));
  (opts.actions || []).forEach(function (a) {
    _footBtn(sh.footEl, a.label, function () { a.onClick(sh.close); });
  });

  function render(path) {
    sh.listEl.innerHTML = '<div style="padding:14px;color:var(--text-dim,#8b949e);">' + _esc(t('forms.picker.loading')) + '</div>';
    sh.titleEl.textContent = (opts.title || t('forms.browser.title')) + ' — /' + (path || '');
    browse(opts.root, path).then(function (j) {
      var entries = (j.entries || []).filter(function (e) {
        return e.type === 'dir' || !accept || e.name.toLowerCase().endsWith(accept);
      });
      sh.listEl.innerHTML = '';
      if (path) {
        var up = document.createElement('button');
        up.style.cssText = _ROW;
        up.innerHTML = '<span style="flex:1;">../</span>';
        up.onclick = function () { render(path.split('/').slice(0, -1).join('/')); };
        sh.listEl.appendChild(up);
      }
      if (!entries.length) {
        sh.listEl.insertAdjacentHTML('beforeend',
          '<div style="padding:14px;color:var(--text-dim,#8b949e);">' +
          _esc(accept ? t('forms.browser.empty_matching', { ext: accept }) : t('forms.browser.empty')) + '</div>');
        return;
      }
      entries.forEach(function (e) {
        var isDir = e.type === 'dir';
        var row = document.createElement('button');
        row.style.cssText = _ROW;
        row.onmouseenter = function () { row.style.background = 'var(--panel-2,rgba(255,255,255,.05))'; };
        row.onmouseleave = function () { row.style.background = 'none'; };
        row.innerHTML = '<span style="flex:1;word-break:break-all;">' +
          _esc(e.name) + (isDir ? '/' : '') + '</span><span style="' + _DIM + '">' +
          _esc(isDir ? '' : [_when(e.modified), _kb(e.size)].filter(Boolean).join(' · ')) +
          '</span>';
        var child = (path ? path + '/' : '') + e.name;
        row.onclick = isDir
          ? function () { render(child); }
          : function () { sh.close(); onPick(child); };
        sh.listEl.appendChild(row);
      });
    }).catch(function (err) {
      sh.listEl.innerHTML = '<div style="padding:14px;color:var(--red,#f85149);">' +
        _esc(t('forms.browser.failed', { error: err.message })) + '</div>';
    });
  }
  render(opts.start || '');
  return sh;
}

// ── One-call wiring for a page ─────────────────────────────────────────────
// opts: { kind, saveButton, restoreButton, getData()->obj|null, applyData(obj),
//         label?:string|fn, hasData?:()->bool, texts?:{notValid, confirmReplace, pickerTitle} }
// texts names a page's own keys for the three messages that name what is being
// loaded ("not a valid net log"): a whole sentence per page, because other
// languages do not build it by swapping one noun in.
function attach(opts) {
  var kind = opts.kind;
  var texts = Object.assign({ notValid: 'forms.toast.not_valid', confirmReplace: 'forms.confirm.replace',
    pickerTitle: 'forms.picker.load_title' }, opts.texts || {});
  if (opts.saveButton) {
    opts.saveButton.addEventListener('click', async function () {
      var data;
      try { data = opts.getData(); } catch (e) { data = null; }
      if (data == null) { toast(t('forms.toast.nothing_to_save'), true); return; }
      var label = typeof opts.label === 'function' ? opts.label() : opts.label;
      var filename = filenameFor(kind, label);
      try {
        var j = await save(kind, filename, JSON.stringify(data, null, 2));
        toast(t('forms.toast.saved', { file: j.saved || filename }));
      } catch (err) { toast(t('forms.toast.save_failed', { error: err.message }), true); }
    });
  }
  if (opts.restoreButton) {
    var rb = opts.restoreButton;
    var word = rb.textContent;
    var key = ['forms.toolbar.load_form', 'forms.toolbar.load_log'].find(function (k) { return t(k) === word; });
    if (key) keepWidest(rb, [key, 'forms.confirm']);
    rb.addEventListener('click', function () {
      // Over a form with data, a second press within 4 s, before the picker (two-press.js, never a dialog).
      if (opts.hasData && opts.hasData() &&
          !confirmPress(rb, t('forms.confirm'), function () { rb.textContent = word; })) {
        toast(t(texts.confirmReplace));
        return;
      }
      openPicker(kind, async function (name) {
        var obj;
        try { obj = await load(kind, name); }
        catch (err) { toast(t('forms.toast.load_failed', { error: err.message }), true); return; }
        if (!obj || typeof obj !== 'object') { toast(t(texts.notValid), true); return; }
        try { opts.applyData(obj); toast(t('forms.toast.loaded', { file: name })); }
        catch (err) { toast(t('forms.toast.load_failed', { error: err.message }), true); }
      }, { title: t(texts.pickerTitle) });
    });
  }
}

// ── Local-machine escape hatches ───────────────────────────────────────────
// The server is the default target everywhere; these two keep the old
// browser-side behaviour available behind an explicitly-labelled button.
function pickLocal(onText, accept) {
  var inp = document.createElement('input');
  inp.type = 'file';
  inp.accept = accept || '.csv';
  inp.style.display = 'none';
  inp.addEventListener('change', function () {
    var f = inp.files && inp.files[0];
    if (f) {
      var r = new FileReader();
      r.onload = function (e) { onText(e.target.result, f.name); };
      r.readAsText(f);
    }
    inp.remove();
  });
  document.body.appendChild(inp);
  inp.click();
}
function saveLocal(filename, text, mime) {
  var blob = new Blob([text], { type: mime || 'text/csv' });
  var url = URL.createObjectURL(blob);
  var a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
}

export { stamp, slug, filenameFor, save, list, load, loadText, browse, readTree, toast, openPicker, openBrowser, attach, pickLocal, saveLocal };
