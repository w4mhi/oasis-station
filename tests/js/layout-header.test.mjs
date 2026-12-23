import test from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { readFileSync } from 'node:fs';

const WEB = new URL('../../src/oasis/web/', import.meta.url);
register(`data:text/javascript,${encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith('/')) return { url: new URL('.' + spec, ${JSON.stringify(WEB.href)}).href, shortCircuit: true };
  return next(spec, ctx);
}`)}`);

const header = await import('/layout/header.js');
const live = await import('/layout/live.js');
const texts = await import('/js/texts.js');
const en = JSON.parse(readFileSync(new URL('../configuration/core/languages/en.json', WEB)));
globalThis.fetch = async () => ({ json: async () => ({ lang: 'en', texts: en }) });
globalThis.location = { protocol: 'http:', hostname: 'localhost' };
const listeners = {};
let streams = 0;
globalThis.EventSource = class {
  constructor() { streams++; }
  addEventListener(type, fn) { listeners[type] = fn; }
};
const send = (topic, data) => listeners.message({ data: JSON.stringify({ topic, data }) });

function element() {
  const classes = new Set();
  return {
    style: {}, classList: { toggle(k, on) { if (on) classes.add(k); else classes.delete(k); }, contains: k => classes.has(k) },
    getBoundingClientRect: () => ({ width: 60 }),
    append(child) { child.parent = this; },
    addEventListener(type, fn) { this[type] = fn; },
    setAttribute(k, v) { this[k] = v; },
    focus() { this.focused = true; },
  };
}

const markup = readFileSync(new URL('index.html', WEB), 'utf8');
const nodes = new Map([...markup.matchAll(/ id="([^"]+)"/g)].map(m => [m[1], element()]));
const get = id => nodes.get(id);
globalThis.document = { documentElement: {}, body: element(), getElementById: get, createElement: element };
await texts.load();

test('portable starts expanded and toggles without a bus', () => {
  header.start({ portable: true });
  assert.equal(get('masthead').hidden, false);
  assert.equal(get('header-toggle').title, 'Collapse');
  get('header-toggle').click();
  assert.equal(get('header-toggle')['aria-expanded'], 'false');
  assert.equal(get('compact').hidden, false);
  assert.equal(get('clk-items').parent, get('compact'));
  assert.equal(streams, 0);
});

test('fresh dashboard, shared live data, actionable fault priority and link loss', () => {
  const cards = [{ service: 'aprs', title: 'APRS' }, { id: 'webssh', title: 'Web SSH' }];
  header.start({ service_cards: cards });
  live.start();
  assert.equal(streams, 1);
  assert.equal(get('compact').hidden, true);
  const toggle = get('header-toggle');
  toggle.click();
  assert.equal(toggle.title, 'Expand');
  assert.equal(get('masthead').hidden, true);
  assert.equal(get('compact-link').textContent, 'RECONNECTING');
  listeners.error();
  assert.match(get('compact-link').textContent, /^OFFLINE SINCE /);
  listeners.open();
  assert.equal(get('compact-link').textContent, '');
  assert.equal(get('compact-health').textContent, '');
  send('safety.status', { mode: 'idle' });
  assert.equal(get('compact-health').textContent, 'HEALTH OK');
  send('system.status', { system: { cpu_temp_c: 81 } });
  assert.equal(get('compact-alert').textContent, 'HOT · TEMP');
  send('system.status', { system: { cpu_temp_c: 50 } });
  assert.equal(get('compact-alert').hidden, true);
  send('safety.battery', { state: 'good', volts: 12.7 });
  assert.equal(get('compact-battery').textContent, 'BATTERY 12.70 V');
  send('hardware.services', [
    { id: 'aprs', installed: true, state: 'silent' },
    { id: 'receiver', installed: true, state: 'stopped', running: false },
  ]);
  const alert = get('compact-alert');
  assert.equal(alert.textContent, 'APRS SILENT');
  send('system.status', { services: { webssh: { state: 'STOPPED' } } });
  assert.equal(alert.textContent, 'Web SSH STOPPED +1');
  assert.equal(get('compact-health').textContent, '');
  send('safety.battery', { state: 'critical', volts: 10 });
  assert.equal(alert.textContent, 'BATTERY CRITICAL +2');
  alert.click();
  assert.equal(toggle['aria-expanded'], 'true');
  assert.equal(get('clk-items').parent, get('clk-card'));
  assert.equal(toggle.focused, true);
  listeners.error();
  assert.equal(get('compact-battery').textContent, '');
  assert.equal(alert.hidden, true);
  listeners.open();
  assert.equal(get('compact-health').textContent, '');
  send('safety.status', { mode: 'armed' });
  assert.equal(get('compact-health').textContent, '');
  assert.ok(markup.indexOf('id="guardian"') < markup.indexOf('<header class="topbar"'));
});

test('the second display starts compact and still allows expansion', () => {
  header.start({ portable: true }, false);
  assert.equal(get('masthead').hidden, true);
  assert.equal(get('header-toggle').title, 'Expand');
  get('header-toggle').click();
  assert.equal(get('masthead').hidden, false);
});
