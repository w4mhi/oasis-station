// The handbook's screenshot mask (specs/2026-10-21-handbook-spec.md): run in the
// browser tab being photographed, never on the station. It swaps the words the
// mask list names (tools-dev/handbook-mask.json, gitignored: it names the
// operator's details) and blanks what its patterns match (a position's latitude
// and longitude), swaps every callsign but those kept for a generic one (the same
// call, the same swap: N0AAA, N0AAB...; decided 2026-10-23: other hams are never
// shown; a lowercase one too, and every e-mail address), in the text, in form
// fields and in same-origin frames (a frame of another origin, Pat's: the automation
// runs this in that frame too), and keeps doing it as the page repaints (a
// MutationObserver). The footer is left alone.
// `tools-dev/handbook-shots mask` prints this with the list filled in.
(function mask(list) {
  const swaps = Object.entries(list.replace || {}).sort((a, b) => b[0].length - a[0].length);
  const patterns = (list.patterns || []).map(([re, to]) => [new RegExp(re, 'g'), to]);
  const calls = list.calls || {};
  const keep = new Set([...(calls.keep || []), 'N0CALL', 'WL2K', 'C4FM'].map((c) => c.toUpperCase()));
  const given = window.__oasisCalls = window.__oasisCalls || new Map();
  const CALL = /\b(?:[A-Z]{1,2})[0-9][A-Z]{1,4}\b/g;
  const LOWER = /\b[a-z]{1,2}[0-9][a-z]{1,4}\b/g;          // a call in a comment, an e-mail, a path
  const MAIL = /\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b/g;
  const generic = (n) => (calls.prefix || 'N0') + [26 * 26, 26, 1].map((d) => String.fromCharCode(65 + (Math.floor(n / d) % 26))).join('');
  const swapCall = (c) => {
    if (keep.has(c) || [...given.values()].includes(c)) return c;    // a real N0 call is swapped too
    if (!given.has(c)) given.set(c, generic(given.size));
    return given.get(c);
  };
  const fix = (s) => {
    let out = s;
    for (const [from, to] of swaps) out = out.split(from).join(to);
    for (const [re, to] of patterns) out = out.replace(re, to);
    out = out.replace(MAIL, 'user@example.org');
    if (list.calls) out = out.replace(CALL, swapCall).replace(LOWER, (c) => swapCall(c.toUpperCase()).toLowerCase());
    return out;
  };
  const skip = (node) => node.parentElement && node.parentElement.closest('footer, script, style');
  function sweep(root) {
    const doc = root.ownerDocument || root;
    const walk = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      if (skip(n)) continue;
      const v = fix(n.nodeValue);
      if (v !== n.nodeValue) n.nodeValue = v;
    }
    for (const el of root.querySelectorAll ? root.querySelectorAll('input, textarea') : []) {
      const v = fix(el.value);
      if (v !== el.value) el.value = v;
    }
    for (const el of root.querySelectorAll ? root.querySelectorAll('[title]') : []) {
      const v = fix(el.title);
      if (v !== el.title) el.title = v;
    }
  }
  function watch(doc) {
    // Marked on the page, not in a script variable: a frame of another origin (Pat's) is masked
    // from the automation's own script world, and a second run must see the first.
    if (!doc || !doc.documentElement || doc.documentElement.dataset.oasisMasked) return;
    doc.documentElement.dataset.oasisMasked = '1';
    sweep(doc.body);
    new MutationObserver((changes) => {
      for (const c of changes) {
        if (c.type === 'characterData') sweep(c.target.parentElement || doc.body);
        for (const n of c.addedNodes || []) sweep(n.nodeType === 3 ? n.parentElement || doc.body : n);
      }
      for (const f of doc.querySelectorAll('iframe')) {
        try { f.contentDocument && f.contentDocument.body && watch(f.contentDocument); } catch { /* another origin */ }
      }
    }).observe(doc.body, { subtree: true, childList: true, characterData: true });
    for (const f of doc.querySelectorAll('iframe')) {
      f.addEventListener('load', () => { try { watch(f.contentDocument); } catch { /* another origin */ } });
      try { f.contentDocument && f.contentDocument.body && watch(f.contentDocument); } catch { /* another origin */ }
    }
  }
  watch(document);
  return 'masked';
}(window.__oasisMask || {}));
