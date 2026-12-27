'use strict';

const { randomUUID } = require('node:crypto');
const { validate, workerInput } = require('./reader.cjs');
const { syntheticHost, buildRefs } = require('./host.cjs');
const { countAudit } = require('./count-audit.cjs');

const tabs = ['需求对照', '决策追踪', '研发与测试', '会前准备'];
const changes = [['需求变更','change'], ['业务规则缺口','gap'], ['风险与追问','risk']];
const brief = [['会前提纲','brief'], ['需要带到下一次会议的问题','repeat']];
const sections = {
  baseline: [changes,
    [['未决问题','high'], ['未配对问句','other'], ['决策时间线','timeline'], ['问题与答复','resolved']],
    [['技术检查建议','impact'], ['验收用例草稿','case']],
    [...brief, ['未配对问句','repeat']]],
  candidate: [changes,
    [['未决问题','high'], ['疑似答复','possible'], ['其他问句','other'], ['决策时间线','timeline'], ['问题与答复','resolved']],
    [['规则缺口','repeat'], ['检查建议','check'], ['可判定用例','case']],
    [...brief, ['疑似答复','repeat'], ['其他问句','repeat']]],
};
const kinds = { 正向:'positive', 边界:'boundary', 反向:'negative', 异常:'exception' };
const eventStates = { 当前记录:'current', 已被替代:'superseded', 已撤回:'withdrawn', 待核对:'uncertain', 已回应:'closed' };
const eventKinds = { 提议:'proposed', 决定:'decided', 调整:'changed', 撤回:'withdrawn',
  待确认:'pending', 答复:'resolved', 问句:'question' };

class Gap extends Error {}
function ensure(value, code = 'missing') {
  if (!value) throw new Gap(code);
}
const root = page => page.locator('section[aria-label="本地需求评审"]');
const failed = page => root(page).locator(':scope > div > p[role="alert"]');
const nav = page => root(page).locator('nav[aria-label="评审视图"]');

function labels(packet) {
  const { speeches, baseline } = workerInput(packet);
  const date = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai' });
  const catalog = new Map();
  for (const item of [...speeches, ...baseline]) {
    const seconds = Math.floor(item.startMs / 1000);
    const label = (item.chunkId ? [item.filename, item.version, item.heading] :
      [item.meetingTitle, date.format(new Date(item.startedAt)), item.speaker,
        Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0')]).filter(Boolean).join(' · ');
    if (!catalog.has(label)) catalog.set(label, []);
    catalog.get(label).push(item);
  }
  return catalog;
}

function span(item, start16 = 0, end16 = item.text.length) {
  const chars = Array.from(item.text);
  const start = Array.from(item.text.slice(0, start16)).length;
  const end = Array.from(item.text.slice(0, end16)).length;
  ensure(start < end && end <= chars.length && chars.slice(start, end).join('') === item.text.slice(start16, end16),
    'mismatch');
  return { source: item.utteranceId || item.chunkId, version: item.version ?? null, start, end };
}

function locate(catalog, label, text) {
  const matches = catalog.get(label)?.filter(row => row.text === text) || [];
  ensure(matches.length, 'mismatch');
  ensure(matches.length === 1, 'ambiguous');
  return matches[0];
}

// A single utterance can contain independent questions. Resolve the verbatim
// excerpts the UI actually shows, including paired question/answer excerpts.
// For citations of an entire utterance (e.g. a test draft) keep the whole row.
function rowPositions(item, quotes) {
  if (!item.utteranceId) return [span(item)];
  const spans = [];
  for (const quote of new Set(quotes.filter(Boolean))) {
    const start = item.text.indexOf(quote);
    if (start < 0) continue;
    ensure(item.text.indexOf(quote,start+1) === -1, 'ambiguous');
    spans.push(span(item,start,start+quote.length));
  }
  return spans.length ? spans.sort((a,b) => a.start-b.start) : [span(item)];
}

// The renderer can concatenate qualifiers, body and suffix without the
// whitespace between them. Keep each exact source interval, never a normalized
// string or the first occurrence of a repeated clause.
function binding(items, quote) {
  ensure(items.length && quote, 'missing');
  ensure(items.every(x => x.chunkId), 'mismatch');
  const full = items.map(item => item.text.indexOf(quote));
  if (full.every(i => i >= 0)) {
    return items.map((item,i) => {
      ensure(item.text.indexOf(quote, full[i]+1) === -1, 'ambiguous');
      return span(item, full[i], full[i] + quote.length);
    });
  }
  ensure(items.every((item,i) => i === 0 || (item.docId === items[0].docId &&
    item.version === items[0].version && item.chunkIndex > items[i-1].chunkIndex)), 'mismatch');
  const positions = [];
  let remaining = quote;
  for (const item of items) {
    const size = positions.length;
    const sentences = [...item.text.matchAll(/[^。；;！!？?\r\n]+[。；;！!？?]*/gu)]
      .map(m => m[0].trim()).filter(Boolean);
    for (const part of sentences) {
      if (!remaining.startsWith(part)) continue;
      const start = item.text.indexOf(part);
      ensure(item.text.indexOf(part,start+1) === -1, 'ambiguous');
      positions.push(span(item,start,start+part.length));
      remaining = remaining.slice(part.length);
    }
    ensure(positions.length > size, 'mismatch');
  }
  ensure(!remaining, 'mismatch');
  return positions;
}

async function openSource(page, button, catalog) {
  const label = await button.getAttribute('title');
  const dialog = page.getByRole('dialog', { name: '核对原始出处' });
  const quote = dialog.locator('blockquote');
  try {
    await button.click();
    await quote.or(failed(page)).first().waitFor({ timeout: 32000 });
    if (await failed(page).isVisible()) throw new Gap('stale');
    ensure(await dialog.locator('p').textContent() === label, 'mismatch');
    return locate(catalog, label, await quote.textContent());
  } finally {
    if (await dialog.isVisible()) {
      await page.keyboard.press('Escape');
      await dialog.waitFor({ state: 'hidden' });
    }
  }
}

async function readSources(page, container, catalog) {
  const buttons = container.locator(':scope > div > button[title]');
  const n = await buttons.count();
  const opened = [];
  let reason = n ? null : 'missing';
  for (let i=0; i<n; i++) {
    try { opened.push(await openSource(page, buttons.nth(i), catalog)); }
    catch (e) {
      reason = e instanceof Gap ? e.message : 'missing';
      opened.push(null);
      if (reason === 'stale') break;
    }
  }
  return { reason, opened };
}

function link(sources, direct, quote, rank) {
  const row = { rank, direct, positions: [], reason: sources.reason };
  if (row.reason) return row;
  try { row.positions = binding(sources.opened.filter(item => item.chunkId), quote); }
  catch (e) { row.reason = e instanceof Gap ? e.message : 'missing'; }
  return row;
}

async function leads(page, article, catalog, links) {
  const toggle = article.getByRole('button', { name: /^可能相关，需核对/ });
  if (!await toggle.count()) return;
  const n = Number((await toggle.textContent()).match(/\d+$/)?.[0]);
  ensure(n > 0 && n <= 3);
  await toggle.click();
  const list = toggle.locator('..').locator(':scope > div');
  await list.first().or(failed(page)).first().waitFor({ timeout: 32000 });
  if (await failed(page).isVisible()) throw new Gap('stale');
  ensure(await list.count() === n);
  for (let i=0; i<n; i++) {
    const item = list.nth(i);
    const text = await item.locator(':scope > p').textContent();
    const quote = text.match(/句。“([\s\S]+)” 与本次需求都有“/)?.[1];
    const result = link(await readSources(page, item, catalog), false, quote, links.length+1);
    links.push(result);
    if (result.reason === 'stale') throw new Gap('stale');
  }
}

async function readArticle(page, article, catalog, row, drafts) {
  const value = await article.evaluate(el => {
    const h = el.querySelector('h4');
    const fields = [...el.querySelectorAll('dd')].map(x => x.textContent);
    const excerpt = label => [...el.querySelectorAll('div')]
      .find(x => x.childElementCount === 0 && x.textContent === label)?.nextSibling?.textContent ?? null;
    return { title: h?.textContent, badge: h?.previousElementSibling?.textContent,
      state: h?.nextElementSibling?.textContent, fields,
      missing: el.querySelector(':scope > p')?.textContent ?? null,
      before: excerpt('对照原文'), after: excerpt('本次表述') };
  });
  ensure(value.title);
  if (row.kind === 'check' && !value.fields.length) row.kind = 'impact';
  if (row.kind === 'change' && value.before) row.direct = true;
  if (Object.hasOwn(eventKinds, value.badge)) {
    row.event = eventKinds[value.badge];
    row.status = eventStates[value.state] ?? null;
  }
  const { opened, reason } = await readSources(page, article, catalog);
  row.reason = reason;
  const quotes = row.kind === 'change' ? [value.after] : value.fields.length ? [] :
    [value.before,value.after,value.missing];
  try { row.positions = opened.filter(Boolean).flatMap(item => rowPositions(item,quotes)); }
  catch { row.reason = reason || 'ambiguous'; }
  row.references = opened.filter(Boolean).map(item => item.chunkId || item.utteranceId);
  if (row.direct) row.links.push(link({ opened, reason }, true, value.before, 1));
  if (reason === 'stale') throw new Gap('stale');
  if (row.kind === 'change') await leads(page, article, catalog, row.links);
  if (row.kind === 'case' || row.kind === 'check') {
    ensure(value.fields.length === 3 && Object.hasOwn(kinds, value.badge));
    const [given, when, then] = value.fields;
    drafts.push({ kind: kinds[value.badge], title: value.title, given, when, then,
      testable: row.kind === 'case', missing: value.missing, sourceIds: opened.map(item => item?.id ?? null) });
  }
}

async function exhaust(section, title) {
  const heading = section.locator(':scope > h3');
  ensure(await section.count() === 1 && await heading.isVisible());
  const text = await heading.textContent();
  ensure(text.startsWith(title));
  const n = Number(text.match(/\d+$/)?.[0]);
  ensure(Number.isSafeInteger(n));
  const expand = heading.getByRole('button');
  if (await expand.count()) {
    ensure(await expand.getAttribute('aria-expanded') === 'false');
    await expand.click();
    ensure(await expand.getAttribute('aria-expanded') === 'true');
  }
  const rows = section.locator('article');
  const more = section.getByRole('button', { name: /^继续显示/ });
  for (let limit=10;;limit+=20) {
    ensure(await rows.count() === Math.min(n,limit));
    if (n <= limit) break;
    ensure((await more.textContent()).includes('还剩 ' + (n-limit) + ' 条'));
    await more.click();
  }
  ensure(!await more.count());
  return n;
}

async function collect(host, arm, output) {
  const { page, snapshot } = host;
  const catalog = labels(snapshot);
  const drafts = [];
  await page.getByRole('button', { name: '生成评审草稿', exact: true }).click();
  await nav(page).or(failed(page)).first().waitFor({ timeout: 32000 });
  if (await failed(page).isVisible()) {
    throw new Gap((await failed(page).textContent()).includes('超时') ? 'timeout' : 'worker');
  }
  for (const [view, panels] of sections[arm].entries()) {
    const tab = tabs[view];
    const button = nav(page).getByRole('button', { name: tab, exact: true });
    if (view) await button.click();
    ensure(await button.getAttribute('aria-pressed') === 'true');
    for (const [name, kind] of panels) {
      const panel = root(page).locator('section[aria-label="' + name + '"]');
      const n = await exhaust(panel, name);
      output.totals.panels.push({ tab, section: name, count: n });
      for (let i=0; i<n; i++) {
        const row = { id: 'R' + (output.rows.length+1), tab, section: name, ordinal: i+1,
          kind, visible: true, direct: false, positions: [], reason: null, links: [], references: [] };
        output.rows.push(row);
        await readArticle(page, panel.locator('article').nth(i), catalog, row, drafts);
      }
    }
  }
  ensure(!host.counts.errors && !host.counts.denied && host.counts.workers === 1 && host.counts.ended === 1, 'host');
  if (arm === 'candidate') {
    const audit = await countAudit(snapshot, { complete: true, drafts });
    output.totals.audit = audit;
    output.before_merge = audit.before_merge;
    if (audit.equivalent === false) throw new Gap('different');
    if (!audit.equivalent) throw new Gap('probe');
  }
  output.state = 'ok';
}

function failureState(code, rowCount) {
  const state = ({ timeout:'timeout', worker:'error', host:'error', different:'error',
    stale:'no_evidence', probe:'no_evidence' })[code] ?? 'missing';
  // A failed continuation is still the first observed run. Preserve its
  // ranks for Q, never collapse a partial result into a missing run.
  return state === 'missing' && rowCount ? 'no_evidence' : state;
}

async function runSynthetic(arm, input) {
  const { snapshot_ref } = validate(input);
  ensure(typeof arm === 'string' && Object.hasOwn(buildRefs,arm), 'invalid_input');
  const output = { observation: randomUUID(), snapshot_ref, build_ref: buildRefs[arm], track: 'synthetic',
    state: 'missing', rows: [], totals: { panels: [] }, before_merge: null, exception_code: null };
  let host;
  try {
    host = await syntheticHost(arm,input);
    await collect(host,arm,output);
  } catch (e) {
    let code = e instanceof Gap ? e.message : !host ? 'environment_gap' : 'missing';
    if (arm === 'candidate' && code === 'worker' && host.counts.workers === 1) {
      const audit = await countAudit(host.snapshot, { failed: true });
      output.totals.audit = audit;
      if (audit.equivalent === false) code = 'different';
    }
    output.exception_code = code;
    output.state = failureState(code,output.rows.length);
  } finally {
    if (host) {
      try { await host.close(); }
      catch { output.state = 'error'; output.exception_code = 'cleanup'; }
    }
  }
  return output;
}

// Reject duplicate keys (including escaped aliases) before the private pipe
// projection reaches a browser. Count object members lexically and after parsing.
function parseWire(bytes) {
  try { return parseMembers(bytes); }
  catch { throw new Gap('invalid_input'); }
}
function parseMembers(bytes) {
  ensure(bytes.length <= 32*1024*1024, 'invalid_input');
  const s = new TextDecoder('utf-8', { fatal:true, ignoreBOM:true }).decode(bytes);
  let quoted = false, keys = 0, parsed = 0;
  for (let i=0; i<s.length; i++) {
    if (quoted && s[i] === '\\') i++;
    else if (s[i] === '"') quoted = !quoted;
    else if (!quoted && s[i] === ':') keys++;
    else if (!quoted && /[.eE+-]/.test(s[i]) && /[0-9]/.test(s[i-1])) throw new Gap('invalid_input');
  }
  const item = JSON.parse(s, (key, value) => {
    ensure(!/[\uD800-\uDFFF]/u.test(key), 'invalid_input');
    if (typeof value === 'string') ensure(!/[\uD800-\uDFFF]/u.test(value), 'invalid_input');
    if (typeof value === 'number') ensure(Number.isSafeInteger(value), 'invalid_input');
    if (value && typeof value === 'object' && !Array.isArray(value)) parsed += Object.keys(value).length;
    return value;
  });
  ensure(keys === parsed && item && typeof item === 'object' && !Array.isArray(item), 'invalid_input');
  return item;
}

function decode(bytes) {
  return validate(parseWire(bytes));
}
if (require.main === module) {
  (async () => {
    ensure(process.argv.length === 3);
    const parts = [];
    let size = 0;
    for await (const bytes of process.stdin) {
      size += bytes.length;
      ensure(size <= 32*1024*1024);
      parts.push(bytes);
    }
    const output = await runSynthetic(process.argv[2],decode(Buffer.concat(parts)));
    process.stdout.write(JSON.stringify(output) + '\n');
  })().catch(() => {
    process.stderr.write('invalid_input\n');
    process.exitCode = 2;
  });
}
module.exports = { runSynthetic, collect, labels, locate, span, binding, link, exhaust, sections,
  decode, parseWire, failureState };
