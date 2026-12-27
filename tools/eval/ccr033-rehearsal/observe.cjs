'use strict';

// Automatic A17 only. The delegated page below never modifies the renderer,
// the Playwright objects or the frozen reader. Record the exact resolved values
// used by that reader before it switches panels or closes the page.
const {createHash} = require('node:crypto');
const {buildRefs} = require('./assets.cjs');
const {prepare, commitment} = require('./capture.cjs');
const {check} = require('./locate.cjs');
const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
const ref = value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(value);

function delegate(target, methods) {
  return new Proxy(target, {get(object, name) {
    if (Object.hasOwn(methods, name)) return methods[name];
    const item = object[name];
    return typeof item === 'function' ? item.bind(object) : item;
  }});
}

function expansion(node, record, paragraph = false) {
  const child = selector => expansion(node.locator(selector), record, selector === ':scope > p');
  return delegate(node, {
    locator: child,
    nth: index => expansion(node.nth(index), record),
    async textContent() {
      const value = await node.textContent();
      if (paragraph) record.expanded.push(value);
      return value;
    },
  });
}

function article(card, section, ordinal, log) {
  const record = {section, ordinal, content:null, expanded:[]};
  log.push(record);
  return delegate(card, {
    async evaluate(...args) {
      const value = await card.evaluate(...args);
      const {title, badge, status, paragraph, old, current, details} = value;
      record.content = {title:title ?? null, badge:badge ?? null, status:status ?? null,
        paragraph, old, current, details:details.slice()};
      return value;
    },
    getByRole(...args) {
      const button = card.getByRole(...args);
      return expansion(button, record);
    },
  });
}

function tap(page, log) {
  return delegate(page, {
    locator(selector) {
      const root = page.locator(selector);
      if (selector !== 'section[aria-label="本地需求评审"]') return root;
      return delegate(root, {
        locator(path) {
          const panel = root.locator(path);
          const key = path.match(/^section\[aria-label="([^"]+)"\]$/);
          if (!key) return panel;
          return delegate(panel, {
            locator(target) {
              const cards = panel.locator(target);
              if (target !== 'article') return cards;
              return delegate(cards, {nth: i => article(cards.nth(i), key[1], i+1, log)});
            },
          });
        },
      });
    },
  });
}

async function run({arm, input, domain, commitment: expected, open, authorize,
                    recheck, consume, seal, material, signal}) {
  check(domain && Object.keys(domain).sort().join(' ') === 'batch epoch freeze run' &&
    ref(domain.batch) && ref(domain.run) && ref(domain.freeze) &&
    Number.isSafeInteger(domain.epoch) && domain.epoch > 0 &&
    [open, authorize, recheck, consume, seal].every(fn => typeof fn === 'function'), 'denied');
  const copy = structuredClone(input);
  check(Object.hasOwn(buildRefs,arm) && commitment(copy) === expected, 'conflict');
  const key = Object.freeze({...domain, arm, snapshot_ref:copy.snapshot_ref,
    build_ref:buildRefs[arm], commitment:expected});
  const current = () => authorize(key) === true;
  const critical = async phase => check(current() && await recheck(key,phase) === true &&
    current() && !signal?.aborted, 'denied');
  const log = [];
  let task;
  const observe = prepare({arm, material, signal, authorize:current,
    plan:[{snapshot_ref:key.snapshot_ref, commitment:expected, track:'synthetic'}],
    consume:async () => {
      await critical('consume');
      task = await consume(key);
      check(ref(task), 'conflict');
      return true;
    },
    open:async (role, sample, guard) => {
      await critical('open');
      const host = await open(role, sample, guard);
      return {page:tap(host.page,log), counts:host.counts, snapshot:host.snapshot,
        close:() => host.close()};
    },
  });
  const raw = await observe(copy);
  check(log.length <= raw.rows.length, 'conflict');
  const rows = raw.rows.map((row, i) => {
    const item = log[i];
    const bound = item && item.section === row.section && item.ordinal === row.ordinal;
    return {row:row.id, order:i+1, tab:row.tab, section:row.section, ordinal:row.ordinal,
      content:bound ? item.content : null, expanded:bound ? item.expanded : [],
      source:row.reason, links:row.links.map(link => link.reason),
      stale:row.reason === 'stale' || row.links.some(link => link.reason === 'stale')};
  });
  const seen = {task, key, observation:raw.observation, raw_ref:digest(raw), rows};
  seen.root = digest(seen);
  await critical('seal');
  const pair = {raw, seen};
  check(await seal(structuredClone(pair)) === true, 'denied');
  return pair;
}

module.exports = {run};
