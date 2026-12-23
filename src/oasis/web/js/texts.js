// Operator-facing text in the station's language (languages/, plus
// each plugin's and country pack's own languages/ folder; see common/texts.py).
// Every word a page shows comes from here: labels, buttons, headings, tooltips,
// placeholders, status lines, toasts and prompts.
//
// Markup names a key, this module fills it in:
//   <button data-text="netlog.close">            textContent
//   <p data-html="solar.howto.html">             innerHTML (keys ending .html
//                                                carry our own trusted markup)
//   <input data-placeholder="..." data-title="..." data-aria-label="...">
// Code asks for one:   t('netlog.toast.saved', { name })   ->  "... {name} ..."
//
// A placeholder named *_text holds another key and is replaced by its text. A
// key with plural variants is chosen by vars.n through Intl.PluralRules, so
// Romanian's one / few / other works the same way as English's one / other.

let table = {};
let lang = 'en';
let rules = new Intl.PluralRules('en');
let loading = null;

export function load() {
  if (!loading) {
    loading = fetch('/api/texts', { cache: 'no-cache' })
      .then((r) => r.json())
      .then((d) => {
        table = d.texts || {};
        lang = d.lang || 'en';
        rules = new Intl.PluralRules(lang);
        document.documentElement.lang = lang;
        return table;
      })
      .catch(() => table);
  }
  return loading;
}

// The station's language code, for Intl formatting (dates, sorting).
export function language() {
  return lang;
}

// Whether a key has a text (a port's own name exists only where a kind has several).
export const has = (key) => Object.prototype.hasOwnProperty.call(table, key);

// The text for a key, with {name} placeholders filled from vars. A missing key
// shows the key itself, so a gap is visible instead of silently empty.
function render(tbl, plural, key, vars) {
  const own = (k) => Object.prototype.hasOwnProperty.call(tbl, k);
  if ('n' in vars && own(`${key}.other`)) {
    const form = `${key}.${plural.select(vars.n)}`;
    key = own(form) ? form : `${key}.other`;
  }
  const raw = own(key) ? tbl[key] : key;
  return raw.replace(/\{(\w+)\}/g, (m, name) => {
    if (!(name in vars)) return m;
    return name.endsWith('_text') ? render(tbl, plural, vars[name], {}) : String(vars[name]);
  });
}

export const t = (key, vars = {}) => render(table, rules, key, vars);

// t() for another shipped language (the voice speaks its own): the station's
// table when the server has no such language.
export async function translator(code) {
  const d = await (await fetch(`/api/texts?lang=${encodeURIComponent(code)}`, { cache: 'no-cache' })).json();
  const tbl = d.texts || {};
  const plural = new Intl.PluralRules(d.lang || 'en');
  return (key, vars = {}) => render(tbl, plural, key, vars);
}

// Fill every keyed element under root.
export function apply(root = document) {
  root.querySelectorAll('[data-text]').forEach((el) => { el.textContent = t(el.dataset.text); });
  root.querySelectorAll('[data-html]').forEach((el) => { el.innerHTML = t(el.dataset.html); });
  root.querySelectorAll('[data-placeholder]').forEach((el) => { el.placeholder = t(el.dataset.placeholder); });
  root.querySelectorAll('[data-title]').forEach((el) => { el.title = t(el.dataset.title); });
  root.querySelectorAll('[data-aria-label]').forEach((el) => { el.setAttribute('aria-label', t(el.dataset.ariaLabel)); });
}

// For a page: load the table, then fill the document.
export async function ready(root = document) {
  await load();
  apply(root);
}

// A whole number, grouped only where the language's decimal mark is the dot
// (11,175 in English; 11175 in Romanian, where 11.175 would read as a decimal).
export function whole(n) {
  const v = Math.round(n);
  const dot = new Intl.NumberFormat(lang).format(1.5).includes('.');
  return dot ? v.toLocaleString('en-US') : String(v);
}

// A date or time in the station's language. options are Intl.DateTimeFormat's.
export function formatDate(date, options) {
  return new Intl.DateTimeFormat(lang, options).format(date);
}

// A service's name: a per-device one (cat@<device>, one per radio) is named by its service.
export const serviceName = (id) => t(`hardware.service.${String(id || '').split('@')[0]}`);
