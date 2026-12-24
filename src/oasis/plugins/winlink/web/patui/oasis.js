// OASIS's overlay on Pat's page, at Pat's origin. Always: the mailbox search
// (subject, sender, id; bodies on request) and Mark unread in a message's menu. Framed in WINLINK it also hands
// the panel, by postMessage to OASIS's origin only and as text only, Pat's
// connection log (#console, cleared when a session starts), the inbox
// counts (on load and on Pat's own UpdateMailbox), Pat's flash line (#navbar_status,
// "No new messages.": 5 s, then faded, so hidden here and kept in the panel's
// STATUS card) and its connection status (#status_text).
(function () {
  'use strict';
  var root = document.documentElement;
  var OASIS = location.protocol + '//' + location.hostname + ':8083';
  var TEXTS = {};
  // The overlay's words, in the station's language (oasis-web renders dist/oasis/texts.json).
  function t(key, vars) {
    return String(TEXTS[key] || key).replace(/\{(\w+)\}/g, function (m, k) { return vars && k in vars ? vars[k] : m; });
  }

  // ── search: subject, sender, message id; bodies on request (Pat has none) ──
  var bodies = {};                  // MID -> lowercased body, fetched on demand
  function rows() { return Array.prototype.slice.call(document.querySelectorAll('#folder table tbody tr')); }
  function folder() {
    var a = document.querySelector('li.active > a[data-folder]');
    return a ? a.getAttribute('data-folder') : 'in';
  }
  function matches(rowText, body, term, deep) {
    if (!term) return true;
    var q = term.toLowerCase();
    return String(rowText || '').toLowerCase().indexOf(q) >= 0 || !!(deep && body && body.indexOf(q) >= 0);
  }
  function status(text) { var c = document.getElementById('oasis-count'); if (c) c.textContent = text; }
  function apply() {
    var q = document.getElementById('oasis-q');
    var term = q ? q.value.trim() : '';
    var deep = !!(document.getElementById('oasis-deep') || {}).checked;
    var all = rows(), shown = 0;
    all.forEach(function (tr) {
      var hit = matches(tr.textContent, bodies[tr.id], term, deep);
      tr.style.display = hit ? '' : 'none';
      if (hit) shown++;
    });
    status(term ? t('winlink.patui.search.shown', { shown: shown, total: all.length }) : '');
  }
  // Pat's own message endpoint, four at a time: a Pi with a large mailbox is not hit at once.
  function fetchBodies() {
    var box = folder();
    var queue = rows().map(function (tr) { return tr.id; }).filter(function (mid) { return mid && bodies[mid] === undefined; });
    if (!queue.length) { apply(); return; }
    var active = 0, done = 0, all = queue.length;
    status(t('winlink.patui.search.reading', { done: 0, total: all }));
    function pump() {
      while (active < 4 && queue.length) {
        var mid = queue.shift();
        active++;
        (function (mid) {
          fetch('/api/mailbox/' + encodeURIComponent(box) + '/' + encodeURIComponent(mid), { cache: 'no-store' })
            .then(function (r) { return r.text().then(function (body) { return r.ok ? JSON.parse(body) : null; }); })   // read on every path
            .then(function (m) { bodies[mid] = String((m && (m.Body || m.body)) || '').toLowerCase(); })
            .catch(function () { bodies[mid] = ''; })
            .then(function () {
              active--; done++;
              status(t('winlink.patui.search.reading', { done: done, total: all }));
              if (!queue.length && !active) apply(); else pump();
            });
        })(mid);
      }
    }
    pump();
  }
  function search() {
    var host = document.getElementById('folder');
    if (!host || document.getElementById('oasis-search')) return;
    var row = document.createElement('div');
    row.id = 'oasis-search';
    var q = document.createElement('input');
    q.type = 'text'; q.id = 'oasis-q'; q.className = 'form-control';
    q.placeholder = t('winlink.patui.search.placeholder');
    var label = document.createElement('label');
    label.className = 'oasis-hint';
    var deep = document.createElement('input');
    deep.type = 'checkbox'; deep.id = 'oasis-deep'; deep.checked = true;
    label.append(deep, ' ' + t('winlink.patui.search.bodies'));
    var count = document.createElement('span');
    count.id = 'oasis-count';
    row.append(q, label, count);
    host.parentNode.insertBefore(row, host);
    // Bodies are read only once there is something to look for, then kept by MID.
    var run = function () { if (deep.checked && q.value.trim()) fetchBodies(); else apply(); };
    q.addEventListener('input', run);
    deep.addEventListener('change', run);
    // Pat re-renders the list (a folder, a sync, a read): filter the new rows. Bodies are by MID: kept.
    if (typeof MutationObserver !== 'undefined') {
      new MutationObserver(run)
        .observe(host, { childList: true, subtree: true });
    }
  }
  // ── mark unread: Pat's API sets it both ways, its UI only marks read ──
  var lastMid = null;               // the row the operator last opened
  function unreadItem() {
    var del = document.getElementById('delete_btn');
    if (!del || !del.parentNode || document.getElementById('oasis_unread_btn')) return;
    var li = document.createElement('li');
    var a = document.createElement('a');
    a.href = '#';
    a.id = 'oasis_unread_btn';
    var icon = document.createElement('span');
    icon.className = 'glyphicon glyphicon-envelope';
    a.append(icon, ' ' + t('winlink.patui.unread'));
    li.append(a);
    del.parentNode.parentNode.insertBefore(li, del.parentNode);
    var host = document.getElementById('folder');
    if (host) host.addEventListener('click', function (e) {
      var tr = e.target.closest && e.target.closest('tbody tr');
      if (tr && tr.id) lastMid = tr.id;
    }, true);
    a.addEventListener('click', function (e) {
      e.preventDefault();
      if (!lastMid) return;
      var mid = lastMid;
      // Pat writes X-Unread into the message file: the station's state, not this browser's.
      fetch('/api/mailbox/' + encodeURIComponent(folder()) + '/' + encodeURIComponent(mid) + '/read', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ Read: false })
      }).then(function (r) { return r.text().then(function () { return r; }); })     // read on every path
        .then(function (r) {
          var row = document.getElementById(mid);
          if (r.ok && row) row.classList.add('strong');                         // Pat draws unread as .strong
          status(t(r.ok ? 'winlink.patui.unread.done' : 'winlink.patui.unread.failed'));
        }).catch(function () { status(t('winlink.patui.unread.failed')); });
    });
  }

  // ── no CAT: Pat cannot tune the radio, and a connect with a frequency aborts
  // ("Unable to QSY"). Over AX.25 the frequency is emptied and locked, with a note. ──
  var tunes = true, shared = false;                  // shared: APRS has the radio, so a CONNECT must name its frequency
  function ax25() { var s = document.getElementById('transportSelect'); return !!(s && /^ax25/.test(s.value)); }
  function lockFreq() {
    var f = document.getElementById('freqInput');
    if (!f) return;
    var lock = !tunes && ax25();
    if (lock) f.value = '';                  // the remembered one, or the RMS list's
    f.disabled = lock;
    f.placeholder = lock ? t('winlink.patui.no_cat') : '0000.00';
    f.title = lock ? t('winlink.patui.no_cat_tip') : '';
  }
  function noFreq(e) {                       // refused by the gate too; here it says why
    var f = document.getElementById('freqInput');
    if (!shared || !ax25() || !f || Number(f.value) > 0) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    f.placeholder = t('winlink.patui.freq_first');
    f.focus();
  }
  function readRadio() {
    fetch('dist/oasis/radio.json', { cache: 'no-store' })
      .then(function (r) { return r.text().then(function (body) { return r.ok ? JSON.parse(body) : {}; }); })
      .catch(function () { return {}; })
      .then(function (d) { tunes = !(d && d.radio && d.tunes === false); shared = !!(d && d.shared); lockFreq(); });
  }
  function freqGuard() {
    var modal = document.getElementById('connectModal');
    if (!modal) return;
    // Pat opens its dialog by adding .in: the radio is asked again each time.
    if (typeof MutationObserver !== 'undefined') {
      new MutationObserver(function () { if (modal.classList.contains('in')) readRadio(); })
        .observe(modal, { attributes: true, attributeFilter: ['class'] });
    }
    // Before Pat reads the form (its handlers are on the elements; this one is on the document, first).
    document.addEventListener('click', function (e) {
      if (e.target.closest && e.target.closest('#connect_btn')) { lockFreq(); noFreq(e); }
    }, true);
    document.addEventListener('keypress', function (e) {
      if (e.which === 13 && e.target.closest && e.target.closest('#connectForm')) { lockFreq(); noFreq(e); }
    }, true);
    var sel = document.getElementById('transportSelect');
    if (sel) sel.addEventListener('change', lockFreq);
    readRadio();
  }

  fetch('dist/oasis/texts.json', { cache: 'no-store' })
    .then(function (r) { return r.text().then(function (body) { return r.ok ? JSON.parse(body) : {}; }); })
    .catch(function () { return {}; })
    .then(function (texts) { TEXTS = texts || {}; search(); unreadItem(); freqGuard(); });

  if (!root.hasAttribute('data-oasis-framed')) return;   // the rest is the WINLINK panel's

  function post(msg) {
    try { window.parent.postMessage(msg, OASIS); } catch (e) { /* the log is never worth breaking Pat */ }
  }

  // Pat clears its fixed navbar with a 75px padding: framed, the navbar's real height.
  function clearance() {
    var nav = document.querySelector('.navbar-fixed-top');
    document.body.style.paddingTop = ((nav && nav.offsetHeight) || 50) + 'px';
  }

  var con = document.getElementById('console');
  var pending = null;
  function sendLog() { pending = null; post({ type: 'oasis-winlink-console', text: con ? con.textContent || '' : '' }); }
  if (con && typeof MutationObserver !== 'undefined') {
    new MutationObserver(function () { if (!pending) pending = setTimeout(sendLog, 250); })
      .observe(con, { childList: true, characterData: true, subtree: true });
  }

  function counts() {
    fetch('/api/mailbox/in', { cache: 'no-store' }).then(function (r) {
      return r.text().then(function (body) {          // read on every path
        if (!r.ok) return;
        var list = [];
        try { list = JSON.parse(body) || []; } catch (e) { return; }
        var unread = list.filter(function (m) { return m && m.Unread; }).length;
        post({ type: 'oasis-winlink-mailbox', total: list.length, unread: unread });
      });
    }).catch(function () { /* Pat restarting: the next event says */ });
  }

  // A session starts a fresh log: Pat's console is the whole process's history.
  var busy = false;
  function watch() {
    var ws;
    try { ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws'); } catch (e) { return; }
    ws.onmessage = function (e) {
      var msg;
      try { msg = JSON.parse(e.data); } catch (x) { return; }
      if (msg && msg.UpdateMailbox) counts();
      if (msg && msg.Status) {
        var now = !!(msg.Status.dialing || msg.Status.connected);
        if (now && !busy) {                         // a new session: the log and STATUS start over
          post({ type: 'oasis-winlink-session' });
          if (con) { con.textContent = ''; sendLog(); }
        }
        busy = now;
      }
    };
    ws.onclose = function () { setTimeout(watch, 5000); };
  }

  // Pat writes a flash by emptying #navbar_status, then appending it: the append is the one.
  var flash = document.getElementById('navbar_status');
  if (flash && typeof MutationObserver !== 'undefined') {
    new MutationObserver(function () {
      var text = (flash.textContent || '').trim();
      if (text) post({ type: 'oasis-winlink-flash', text: text });
    }).observe(flash, { childList: true, subtree: true });
  }
  var state = document.getElementById('status_text');
  var statePending = null;
  function sendState() { statePending = null; post({ type: 'oasis-winlink-state', text: state ? (state.textContent || '').trim() : '' }); }
  if (state && typeof MutationObserver !== 'undefined') {
    new MutationObserver(function () { if (!statePending) statePending = setTimeout(sendState, 250); })
      .observe(state, { childList: true, characterData: true, subtree: true });
  }

  clearance();
  sendState();
  window.addEventListener('resize', clearance);
  sendLog();
  counts();
  watch();
})();
