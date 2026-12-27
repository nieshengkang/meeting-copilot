import type { AcceptanceDraft, Baseline, Finding, Speech } from './model';
import { baselineLookup, oppositeBounds, requirements, type LookupResult, type Statement } from './requirementEvidence';
import { key, sentenceStatus } from './decisionPhrases';
import { traceDecisions, type DecisionReport } from './decisions';
import { observable, scenarios } from './requirementScenarios';

export interface RequirementsReport {
  changes: Finding[];
  gaps: Finding[];
  risks: Finding[];
  impacts: Finding[];
  cases: AcceptanceDraft[];
}

function unique(values: string[]): string[] {
  return [...new Set(values)];
}

function sourceIds(statements: Statement[]): string[] {
  return unique(statements.flatMap((s) => s.ids));
}

function differences(a: Statement, b: Statement): string {
  if (a.scope !== b.scope) return '适用范围的表述不同';
  if ((a.intent === '新增' && b.intent === '删除') || (a.intent === '删除' && b.intent === '新增')) return '新增与删除意见并存';
  if (a.limits.length === 1 && b.limits.length === 1) {
    const left = a.limits[0];
    const right = b.limits[0];
    // Upper and lower bounds, and complementary branches, can both apply.
    if (left.dimension !== right.dimension) return '';
    if (oppositeBounds(left.operator, right.operator)) return '';
    if (left.key !== right.key) return left.unit === right.unit ? '数值或等值条件不同' : '单位或计量口径不同';
  }
  if (a.polarity && b.polarity && a.polarity !== b.polarity) return '允许与禁止的表述并存';
  return '';
}

// Compare only comparable statements. Track the tightest bound per side
// to detect impossible intervals without a quadratic all-pairs scan.
function conflictGroups(current: Statement[]): Statement[][] {
  const grouped = new Map<string, Statement[]>();
  for (const rule of current) {
    if (!rule.terms.size || rule.tentative) continue;
    const example = observable(rule.text);
    const key = JSON.stringify([[...rule.terms].sort(), rule.scope, rule.limits[0]?.dimension,
      example && [example.given,example.when]]);
    const group = grouped.get(key) ?? [];
    group.push(rule);
    grouped.set(key, group);
  }
  const conflicts: Statement[][] = [];
  for (const group of grouped.values()) {
    if (group.length < 2) continue;
    const disputed = new Set<Statement>();
    const bySide = new Map<string, Statement[]>();
    const strictest = new Map<string, Statement>();
    for (const rule of group) {
      if (rule.limits.length !== 1) continue;
      const limit = rule.limits[0];
      const side = !limit.operator ? 'value' : /[≥>]/.test(limit.operator) ? 'lower' : 'upper';
      const peers = bySide.get(side) ?? [];
      peers.push(rule);
      bySide.set(side, peers);
      const id = side + limit.base;
      const prior = strictest.get(id)?.limits[0];
      if (!prior || (side === 'lower' ? limit.value > prior.value : limit.value < prior.value)
        || (limit.value === prior.value && /[<>]/.test(limit.operator))) strictest.set(id, rule);
    }
    for (const [side, peers] of bySide) {
      if (new Set(peers.map(r => r.limits[0].key)).size > 1) {
        for (const peer of peers) disputed.add(peer);
      }
      if (side === 'value') continue;
      for (const peer of peers) {
        const limit = peer.limits[0];
        const opposite = strictest.get((side === 'lower' ? 'upper' : 'lower') + limit.base);
        if (!opposite) continue;
        const other = opposite.limits[0];
        const [lo, hi] = side === 'lower' ? [limit, other] : [other, limit];
        if (lo.value > hi.value || (lo.value === hi.value && (lo.operator === '>' || hi.operator === '<'))) {
          disputed.add(peer);
          disputed.add(opposite);
        }
      }
    }
    for (const [field, a, b] of [['polarity', 'allow', 'deny'], ['intent', '新增', '删除']] as const) {
      if (group.some(r => r[field] === a) && group.some(r => r[field] === b)) {
        for (const rule of group) if (rule[field] === a || rule[field] === b) disputed.add(rule);
      }
    }
    if (disputed.size) conflicts.push(group.filter(rule => disputed.has(rule)));
  }
  return conflicts;
}

// Use the same final event state as the timeline and brief. An utterance
// can contain multiple decisions, so the utterance ID alone is insufficient.
function applyLifecycle(rules: Statement[], decisions: DecisionReport, current: ReadonlySet<string>) {
  const unanchored = new Set<Statement>();
  const decidedSubjects = new Set(decisions.timeline
    .filter(e => e.kind === 'decided' || e.state === 'current').map(e => key(e.title)));
  const events = new Map<string, DecisionReport['timeline']>();
  for (const event of decisions.timeline) {
    if (!current.has(event.atId) || event.state === 'current' || event.state === 'closed') continue;
    const entries = events.get(event.atId) ?? [];
    entries.push(event);
    events.set(event.atId, entries);
  }
  for (const rule of rules) {
    const statement = key(rule.text);
    const evidence = new Set(rule.ids);
    for (const id of rule.ids) {
      for (const event of events.get(id) ?? []) {
        if (!statement.includes(key(event.detail))) continue;
        // An isolated threshold can define a conditional test without
        // establishing that it replaced a decision in a different scope.
        if (event.kind === 'changed' && event.state === 'uncertain' && !event.before && !event.caution) {
          if (event.scope || decidedSubjects.has(key(event.title)) || !sentenceStatus(statement).approved) {
            unanchored.add(rule);
          }
          continue;
        }
        rule.tentative = true;
        if (event.caution) for (const ref of event.sourceIds) if (current.has(ref)) evidence.add(ref);
        if (event.endedBy && current.has(event.endedBy)) evidence.add(event.endedBy);
      }
    }
    rule.ids = [...evidence];
  }
  return unanchored;
}

function compare(rule: Statement, lookup: LookupResult, hasDocuments: boolean): Finding {
  const { matches, weak } = lookup;
  const uncertain = rule.tentative;
  const texts = unique(matches.map((s) => s.text));
  const related = unique(matches.map(({ source }) => [source.filename, source.version].filter(Boolean).join(' ')));
  const repeat = rule.ids.length > 1 ? `涉及 ${rule.ids.length} 条发言，请合并核对。` : '';
  const first = matches[0];
  const reason = first && differences(rule, first);
  let title = rule.intent && !uncertain ? `${rule.intent}提议` : '规则待核对';
  let level: Finding['level'] = 'review';
  let detail: string;
  if (!first) {
    if (!hasDocuments) detail = '未选文档，未查询知识库。';
    else if (weak.length) detail = '未找到可直接对照的条款。词项重合不足，以下线索仅供核对。';
    else detail = '知识库中未找到相关内容。' + lookup.reason + '不能据此认定是新增需求。';
  } else if (texts.length > 1 || related.length > 1) {
    title = '多条基准待核对';
    level = 'attention';
    detail = `${related.join('、')} 中${texts.length > 1 ? '有不同表述' : '存在多个来源版本'}。请核对版本、生效日期和适用范围，再选择本次对照依据。`;
  } else if (uncertain) {
    detail = '本次发言未能确认规则生效。请核实提议是否被否决、撤回或仍待答复。';
  } else if (first.text === rule.text) {
    title = '与基准原文一致';
    detail = '本次发言与选中条款相同，未见文字差异。';
    level = 'info';
  } else if (reason) {
    if (!rule.intent) title = '疑似修改';
    detail = `${reason}。请确认是否适用于同一对象和生效周期。`;
  } else {
    detail = '找到相关条款，请对照原句核实适用条件与预期结果。';
  }
  return {
    title: uncertain ? '提问或范围待核对' : title, detail: repeat + detail,
    level, sourceIds: sourceIds([rule, ...matches]),
    ...(weak.length ? { weak } : {}),
    ...(texts.length === 1 && related.length === 1 ? { before: texts[0] } : {}), after: rule.text,
  };
}

/** Pure, local review of a single explicitly selected evidence snapshot. */
export function reviewRequirements(
  current: readonly Speech[], baseline: readonly Baseline[], topic: string,
  decisions = traceDecisions(current, topic), hasDocuments = baseline.length > 0,
): RequirementsReport {
  const report: RequirementsReport = { changes: [], gaps: [], risks: [], impacts: [], cases: [] };
  const rules = requirements(current, topic);
  if (!rules.length) return report;
  const unanchored = applyLifecycle(rules, decisions, new Set(current.map(row => row.id)));
  const lookup = baselineLookup(hasDocuments ? baseline : [], rules);
  const sources = new Set(baseline.map(s=>s.id));
  const conflicts = conflictGroups(rules);
  const disputed = new Set(conflicts.flat());
  const live = new Map<string, Set<string>>();
  const outputs = new Map<string, Set<string>>();
  for (const event of decisions.timeline) {
    if (event.state !== 'current') continue;
    const locations = live.get(event.detail) ?? new Set<string>();
    locations.add(event.atId);
    live.set(event.detail, locations);
    const item = observable(event.detail);
    if (!item) continue;
    const input = item.given + '/' + item.when;
    const results = outputs.get(input) ?? new Set<string>();
    results.add(item.then);
    outputs.set(input,results);
  }
  const merged = new Map<string, Finding | AcceptanceDraft>();
  function incorporate<T extends Finding | AcceptanceDraft>(target:T[], items:T[], group:string, identity:string) {
    for (const row of items) {
      const {sourceIds:refs, ...body} = row;
      const k = JSON.stringify([group, identity, body]);
      const prior = merged.get(k);
      if (prior) prior.sourceIds = unique([...prior.sourceIds, ...refs]);
      else { merged.set(k,row); target.push(row); }
    }
  }
  for (const group of conflicts) {
    report.risks.push({
      title: '会议表述可能冲突', level: 'attention', sourceIds: sourceIds(group),
      detail: `${group.map((s) => `“${s.text}”`).join('、')}。请确认适用条件与最终口径，不能按发言顺序直接覆盖。`,
    });
  }
  let remaining = 2_000_000;
  for (const rule of rules) {
    const result = lookup(rule);
    const { limited } = result;
    const change: Finding = limited ? {
      title: '对照候选过多', detail: result.reason + '请缩小文档或主题范围后重新核对，未选择旧值。',
      level: 'attention', sourceIds: rule.ids, after: rule.text,
    } : compare(rule, result, hasDocuments);
    report.changes.push(change);
    const ambiguous = change.level === 'attention';
    if (ambiguous) {
      report.risks.push({
        title: limited ? change.title : '历史版本或条款存在差异', detail: change.detail,
        sourceIds: change.sourceIds, level: 'attention',
      });
    }
    if (rule.limits.length > 64) throw new RangeError('Too many limits in one statement');
    const raw = rule.text.replace(/[。！？!?；;]+$/,'');
    const example = observable(raw);
    const clash = example && (outputs.get(example.given + '/' + example.when)?.size ?? 0) > 1;
    const pending = disputed.has(rule) || ambiguous || unanchored.has(rule) || !!clash;
    const review = scenarios(rule, pending, rule.ids.every(id=>live.get(raw)?.has(id)));
    remaining -= JSON.stringify([change, review]).length;
    if (remaining < 0) throw new RangeError('Review output exceeds budget');
    const identity = JSON.stringify([key(raw), rule.scope, rule.polarity, rule.intent, pending, rule.tentative,
      rule.limits.map(l=>[l.key,l.unit]), change.sourceIds.filter(id=>sources.has(id))]);
    incorporate(report.gaps, review.gaps, 'gap', identity);
    incorporate(report.risks, review.risks, 'risk', identity);
    incorporate(report.impacts, review.impacts, 'check', identity);
    incorporate(report.cases, review.cases, 'draft', identity);
  }
  return report;
}
