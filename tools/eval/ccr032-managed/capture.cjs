'use strict';

// A17 only. A host opens exactly one approved anonymous copy. No ground truth,
// answer task or timing session enters the automatic observation path.
const {randomUUID, createHash} = require('node:crypto');
const {reader, buildRefs} = require('./assets.cjs');
const {Gap, check, catalogOf, locate, spoken, citation} = require('./locate.cjs');
const {countAudit} = require('./count.cjs');

const TABS = ['需求对照', '决策追踪', '研发与测试', '会前准备'];
const SHARED = {'需求变更':'change', '业务规则缺口':'gap', '风险与追问':'risk'};
const BRIEF = {'会前提纲':'brief', '需要带到下一次会议的问题':'repeat'};
const PANELS = {
  candidate: [SHARED,
    {'未决问题':'high', '疑似答复':'possible', '其他问句':'other',
     '决策时间线':'timeline', '问题与答复':'resolved'},
    {'规则缺口':'repeat', '检查建议':'check', '可判定用例':'case'},
    {...BRIEF, '疑似答复':'repeat', '其他问句':'repeat'}],
  baseline: [SHARED,
    {'未决问题':'high', '未配对问句':'other', '决策时间线':'timeline', '问题与答复':'resolved'},
    {'技术检查建议':'impact', '验收用例草稿':'case'},
    {...BRIEF, '未配对问句':'repeat'}],
};
const NOTES = {提议:'proposed', 决定:'decided', 调整:'changed', 撤回:'withdrawn',
  待确认:'pending', 答复:'resolved', 问句:'question'};
const STATUS = {当前记录:'current', 已被替代:'superseded', 已撤回:'withdrawn', 待核对:'uncertain', 已回应:'closed'};
const TYPES = {正向:'positive', 边界:'boundary', 反向:'negative', 异常:'exception'};

function missingUnless(ok) { check(ok, 'missing'); }

async function exhaust(section, title, guard = () => {}) {
  guard();
  missingUnless(await section.count() === 1);
  const header = section.locator(':scope > h3');
  missingUnless(await header.isVisible());
  const label = await header.textContent();
  const count = Number(label.match(/\d+$/)?.[0]);
  missingUnless(label.startsWith(title) && Number.isSafeInteger(count));
  const toggle = header.getByRole('button');
  if (await toggle.count()) {
    missingUnless(await toggle.getAttribute('aria-expanded') === 'false');
    guard();
    await toggle.click();
    missingUnless(await toggle.getAttribute('aria-expanded') === 'true');
  }
  const articles = section.locator('article');
  const more = section.getByRole('button', {name: /^继续显示/});
  let shown = Math.min(count, 10);
  for (;;) {
    missingUnless(await articles.count() === shown);
    if (shown === count) break;
    missingUnless(await more.count() === 1 &&
      (await more.textContent()).includes('还剩 ' + (count - shown) + ' 条'));
    guard();
    await more.click();
    shown = Math.min(count, shown + 20);
  }
  missingUnless(await more.count() === 0);
  return count;
}

class Inspection {
  constructor(host, workerInput, guard) {
    this.page = host.page;
    this.root = this.page.locator('section[aria-label="本地需求评审"]');
    this.notice = this.root.locator(':scope > div > p[role="alert"]');
    this.navigation = this.root.locator('nav[aria-label="评审视图"]');
    this.catalog = catalogOf(workerInput);
    this.drafts = [];
    this.guard = guard;
  }

  async generate() {
    this.guard();
    const start = this.page.getByRole('button', {name: '生成评审草稿', exact: true});
    await start.click();
    await this.navigation.or(this.notice).or(start).first().waitFor({timeout: 32000});
    if (await this.notice.isVisible()) {
      const text = await this.notice.textContent();
      throw new Gap(text.includes('超时') ? 'timeout' : 'worker');
    }
    if (!await this.navigation.isVisible()) throw new Gap('cancelled');
  }

  async preview(button) {
    this.guard();
    const caption = await button.getAttribute('title');
    const dialog = this.page.getByRole('dialog', {name: '核对原始出处'});
    const text = dialog.locator('blockquote');
    try {
      await button.click();
      await text.or(this.notice).first().waitFor({timeout: 32000});
      if (await this.notice.isVisible()) throw new Gap('stale');
      check(await dialog.locator('p').textContent() === caption);
      this.guard();
      return locate(this.catalog, caption, await text.textContent());
    } finally {
      if (await dialog.isVisible()) {
        await this.page.keyboard.press('Escape');
        await dialog.waitFor({state: 'hidden'});
      }
    }
  }

  async sources(card) {
    const controls = card.locator(':scope > div > button[title]');
    const n = await controls.count();
    const rows = [];
    let reason = n === 0 ? 'missing' : null;
    for (let i = 0; i < n; i++) {
      this.guard();
      try {
        rows.push(await this.preview(controls.nth(i)));
      } catch (err) {
        this.guard();
        rows.push(null);
        reason = err instanceof Gap ? err.code : 'missing';
        if (reason === 'stale') break;
      }
    }
    return {rows, reason};
  }

  async expand(card, row) {
    const button = card.getByRole('button', {name: /^可能相关，需核对/});
    if (!await button.count()) return;
    const n = Number((await button.textContent()).match(/\d+$/)?.[0]);
    missingUnless(n > 0 && n <= 3);
    const list = button.locator('..').locator(':scope > div');
    this.guard();
    await button.click();
    await list.first().or(this.notice).first().waitFor({timeout: 32000});
    if (await this.notice.isVisible()) throw new Gap('stale');
    missingUnless(await list.count() === n);
    for (let i = 0; i < n; ++i) {
      const result = list.nth(i);
      const detail = await result.locator(':scope > p').textContent();
      const fragment = detail.match(/句。“([\s\S]+)” 与本次需求都有“/)?.[1];
      const link = citation(await this.sources(result), fragment, false, row.links.length + 1);
      row.links.push(link);
      if (link.reason === 'stale') throw new Gap('stale');
    }
  }

  async article(card, row) {
    this.guard();
    missingUnless(await card.isVisible());
    const content = await card.evaluate(node => {
      const heading = node.querySelector('h4');
      const paragraphs = [...node.querySelectorAll('div')].filter(div => !div.childElementCount);
      function excerpt(name) {
        return paragraphs.find(div => div.textContent === name)?.nextSibling?.textContent ?? null;
      }
      return {title: heading?.textContent, badge: heading?.previousElementSibling?.textContent,
        status: heading?.nextElementSibling?.textContent,
        details: [...node.querySelectorAll('dd')].map(el => el.textContent),
        paragraph: node.querySelector(':scope > p')?.textContent ?? null,
        old: excerpt('对照原文'), current: excerpt('本次表述')};
    });
    missingUnless(content.title);
    if (row.kind === 'check' && content.details.length === 0) row.kind = 'impact';
    if (row.kind === 'change' && content.old) row.direct = true;
    if (Object.hasOwn(NOTES, content.badge)) {
      row.event = NOTES[content.badge];
      row.status = STATUS[content.status] ?? null;
    }
    const result = await this.sources(card);
    const exposed = result.rows.filter(Boolean);
    row.references = exposed.map(s => s.chunkId || s.utteranceId);
    row.reason = result.reason;
    const excerpts = row.kind === 'change' ? [content.current] :
      content.details.length ? [] : [content.old, content.current, content.paragraph];
    try {
      row.positions = exposed.flatMap(s => spoken(s, excerpts));
    } catch (err) {
      row.reason ??= err instanceof Gap ? err.code : 'missing';
    }
    if (row.direct) row.links.push(citation(result, content.old, true, 1));
    if (row.reason === 'stale') throw new Gap('stale');
    if (row.kind === 'change') await this.expand(card, row);
    if (row.kind === 'check' || row.kind === 'case') {
      missingUnless(content.details.length === 3 && Object.hasOwn(TYPES, content.badge));
      const [given, when, then] = content.details;
      this.drafts.push({kind: TYPES[content.badge], title: content.title, given, when, then,
        testable: row.kind === 'case', missing: content.paragraph,
        sourceIds: result.rows.map(r => r?.id ?? null)});
    }
  }

  async read(arm, raw) {
    await this.generate();
    for (const [i, tab] of TABS.entries()) {
      this.guard();
      const button = this.navigation.getByRole('button', {name: tab, exact: true});
      if (i !== 0) await button.click();
      missingUnless(await button.getAttribute('aria-pressed') === 'true');
      for (const [section, kind] of Object.entries(PANELS[arm][i])) {
        const panel = this.root.locator('section[aria-label="' + section + '"]');
        const count = await exhaust(panel, section, this.guard);
        raw.totals.panels.push({tab, section, count});
        for (let ordinal = 1; ordinal <= count; ordinal++) {
          const row = {id: 'R' + (1 + raw.rows.length), tab, section, ordinal, kind,
            visible: true, direct: false, reason: null, positions: [], links: [], references: []};
          raw.rows.push(row);
          await this.article(panel.locator('article').nth(ordinal - 1), row);
        }
      }
    }
  }
}

function commitment(input) {
  return createHash('sha256').update(JSON.stringify(reader.validate(input))).digest('hex');
}

// Only the controller constructs this plan and supplies the consume-once function.
// The job key omits the business target. Sharing a snapshot never triggers a rerun.
function prepare({arm, plan, open, authorize, consume, material, signal}) {
  check(Object.hasOwn(buildRefs, arm) && typeof arm === 'string', 'invalid_input');
  check(Array.isArray(plan) && plan.length > 0 &&
    [open,authorize,consume].every(fn => typeof fn === 'function'), 'invalid_input');
  const queue = new Map();
  const halt = new AbortController();
  for (const entry of plan) {
    check(entry && Object.keys(entry).sort().join(' ') === 'commitment snapshot_ref track' &&
      typeof entry.snapshot_ref === 'string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(entry.snapshot_ref) &&
      entry.track === 'synthetic' && !queue.has(entry.snapshot_ref) &&
      typeof entry.commitment === 'string' && /^[a-f0-9]{64}$/.test(entry.commitment), 'invalid_input');
    queue.set(entry.snapshot_ref, entry.commitment);
  }
  return async function observe(input) {
    const copy = reader.validate(input);
    const key = copy.snapshot_ref;
    check(queue.get(key) === commitment(copy), 'conflict');
    let host;
    const invalidate = () => {
      halt.abort();
      if (host) void Promise.resolve().then(() => host.close()).catch(() => {});
    };
    const current = () => {
      try {
        if (!halt.signal.aborted && !signal?.aborted && authorize(key) === true) return true;
      } catch { /* Unreadable status is a stop. */ }
      invalidate();
      return false;
    };
    const guard = () => check(current(), 'denied');
    guard();
    queue.delete(key);
    check(await consume(key, 'synthetic', buildRefs[arm]) === true, 'conflict');
    guard();
    const raw = {observation: randomUUID(), snapshot_ref: key, build_ref: buildRefs[arm],
      track: 'synthetic', state: 'missing', rows: [], totals: {panels: []},
      before_merge: null, exception_code: null};
    const expected = commitment(copy);
    const workerInput = reader.workerInput(copy);
    signal?.addEventListener('abort', invalidate, {once: true});
    try {
      host = await open(arm, copy, {authorize: current, onLost: invalidate});
      guard();
      check(commitment(host.snapshot) === expected, 'conflict');
      const inspector = new Inspection(host, workerInput, guard);
      try {
        await inspector.read(arm, raw);
      } catch (err) {
        if (arm === 'candidate' && err instanceof Gap && err.code === 'worker' && host.counts.workers === 1) {
          guard();
          raw.totals.audit = await countAudit(material, workerInput, {failed: true}, halt.signal);
          if (raw.totals.audit.equivalent === false) throw new Gap('different');
        }
        throw err;
      }
      guard();
      const {workers, ended, denied, errors} = host.counts;
      check(workers === 1 && ended === 1 && !denied && !errors, 'host');
      if (arm === 'candidate') {
        const visible = {complete: true, drafts: inspector.drafts};
        const audit = await countAudit(material, workerInput, visible, halt.signal);
        raw.totals.audit = audit;
        raw.before_merge = audit.before_merge;
        if (audit.equivalent === false) throw new Gap('different');
        if (audit.equivalent !== true) throw new Gap('probe');
      }
      raw.state = 'ok';
    } catch (err) {
      const code = err instanceof Gap ? err.code : host ? 'missing' : 'environment_gap';
      raw.exception_code = code;
      raw.state = ({timeout: 'timeout', cancelled: 'undetermined', worker: 'error',
        different: 'error', host: 'error', stale: 'no_evidence', probe: 'no_evidence'})[code]
        ?? (raw.rows.length ? 'no_evidence' : 'missing');
    } finally {
      signal?.removeEventListener('abort', invalidate);
      if (host) {
        try { await host.close(); }
        catch { raw.state = 'error'; raw.exception_code = 'cleanup'; }
      }
    }
    guard();
    return raw;
  };
}

module.exports = {prepare, commitment, exhaust};
