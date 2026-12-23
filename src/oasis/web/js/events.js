// oasis-state's Server-Sent Events (port 8087, the page's host): one
// EventSource per page, opened on first use. subscribe(topic or family, fn);
// retained values are kept and handed to a late subscriber (on connect the bus
// sends them once). onStatus() says live, reconnecting or offline, so a page
// never just looks empty. createBus(port) makes another bus the same way: the
// traffic plugin's (/plugins/traffic/bus.js).

const OFFLINE_AFTER_MS = 10000;

function matches(prefix, topic) {
  return prefix === '*' || topic === prefix || topic.startsWith(`${prefix}.`);
}

// One bus: an EventSource on its port, opened on first use, its retained
// values kept for late subscribers. A {"gone": true} event (the traffic bus: a
// station not heard any more) deletes its retained value and still reaches
// the subscribers, so they drop it too.
export function createBus(port) {
  const subscribers = [];
  const latest = new Map();          // topic -> the last retained envelope
  const statusSubscribers = [];
  let source = null;
  let status = 'reconnecting';
  let lastUp = 0;

  function report(next) {
    if (next === status) return;
    status = next;
    statusSubscribers.forEach((fn) => fn(status));
  }

  function open() {
    if (source) return;
    source = new EventSource(`${location.protocol}//${location.hostname}:${port}/events`);
    source.addEventListener('open', () => {
      lastUp = Date.now();
      report('live');
    });
    source.addEventListener('error', () => {
      if (status === 'live') lastUp = Date.now();
      report(Date.now() - lastUp > OFFLINE_AFTER_MS ? 'offline' : 'reconnecting');
    });
    source.addEventListener('message', (m) => {
      let env;
      try { env = JSON.parse(m.data); } catch (_) { return; }
      if (env.data && env.data.gone) latest.delete(env.topic);
      else if (env.retained) latest.set(env.topic, env);
      subscribers.forEach(([prefix, fn]) => { if (matches(prefix, env.topic)) fn(env); });
    });
  }

  // fn(envelope) for every event whose topic is prefix or under it. Returns an
  // unsubscribe function.
  function subscribe(prefix, fn) {
    const entry = [prefix, fn];
    subscribers.push(entry);
    open();
    latest.forEach((env) => { if (matches(prefix, env.topic)) queueMicrotask(() => fn(env)); });
    return () => {
      const i = subscribers.indexOf(entry);
      if (i >= 0) subscribers.splice(i, 1);
    };
  }

  // fn('live' | 'reconnecting' | 'offline'), now and on every change.
  function onStatus(fn) {
    statusSubscribers.push(fn);
    open();
    fn(status);
  }

  return { subscribe, onStatus };
}

// The control bus (oasis-state, port 8087): devices, services, the station.
const control = createBus(8087);

/** Another of oasis-state's streams (DIAG's /journal), on the page's host. */
export const stateUrl = (path) => `${location.protocol}//${location.hostname}:8087${path}`;
export const { subscribe, onStatus } = control;
