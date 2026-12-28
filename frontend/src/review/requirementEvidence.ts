import { decisionPhrases, mentions, sentenceStatus } from './decisionPhrases';
import type { Baseline, Finding, Speech } from './model';

const unitPattern = /(?:个)?(?:工作日|自然日|小时|分钟|毫秒|天|秒|周|年|月)|日|万元|元|%|折|次|条|份|张|件|笔|人|个|页|字|kb|mb|gb|ms|s\b/i;
const numberPattern = /(?<![\w.])(?:[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[+-]?\d+(?:\.\d+)?|[零一二两三四五六七八九十百千万]{1,10})/;
const valuePattern = new RegExp(
  `(?:(${numberPattern.source})\\s*(?:-|~|至|到|—)\\s*)?(${numberPattern.source})\\s*(${unitPattern.source})`, 'gi',
);
const hasValue = new RegExp(valuePattern.source, 'i');
const edit = /(?:调整|改|变更|变|修改|替换|更新|提高|提升|增加|延长|缩短|降低|降|扩大|放宽|减|涨)(?:为|成|到|至)/;
const pausedEdit = new RegExp('^\\s*,\\s*' + edit.source + '\\s*$');
const immediateEdit = new RegExp('^\\s*' + edit.source + '\\s*$');
type Operator = '≤' | '≥' | '<' | '>' | '';
export interface Limit {
  label: string;
  unit: string;
  value: number;
  base: string;
  operator: Operator;
  key: string;
  dimension: string;
}

export function oppositeBounds(a: Operator, b: Operator): boolean {
  return !!a && !!b && /[>≥]/.test(a) !== /[>≥]/.test(b);
}

// Match the complete expression nearest to the number before applying negation.
// For example “不得小于等于” negates ≤, so equality must also be inverted.
const comparison = /(不(?:得|能|可|应|允许)?|禁止)?(少于|低于|小于|高于|大于|超过|超出|达到|满|不足|<=|>=|[<>≤≥])(或?等于)?$/;

type Inclusion = 'include' | 'exclude' | 'unknown' | undefined;

function operatorAt(prefix: string, suffix: string, note: Inclusion): Operator {
  const nearby = prefix.split(/[，,、]/).pop()!.replace(/\s+/g, '').slice(-20);
  const relation = comparison.exec(nearby);
  let operator: Operator = '';
  let explicitEquality = false;
  if (relation) {
    const [, negated, sign, equal] = relation;
    if (/不$/.test(nearby.slice(0, relation.index))) return '';
    const lower = /^(大于|高于|超过|超出|达到|满|>|≥)/.test(sign) !== !!negated;
    explicitEquality = !!equal || /[=≤≥]/.test(sign);
    const inclusive = (explicitEquality || /^(满|达到)$/.test(sign)) !== !!negated;
    operator = lower ? (inclusive ? '≥' : '>') : (inclusive ? '≤' : '<');
  } else {
    const upper = /最多|至多|上限|最高|最大/.test(nearby);
    const lower = /至少|最少|下限|最低|最小/.test(nearby);
    if (upper !== lower) operator = upper ? '≤' : '≥';
  }
  // “100元以下（不含）” and “100元（不含）以下” use the same boundary.
  const tail = suffix.slice(0, 80).replace(/\s+/g, '');
  const qualifier = tail.replace(/^\([^)]*\)/, '');
  const side: Operator = /^以下/.test(qualifier) ? '≤' : /^以上/.test(qualifier) ? '≥' : '';
  if (oppositeBounds(operator, side)) return '';
  if (!operator) operator = side;
  if (!operator || !note) return operator;
  if (note === 'unknown') return '';
  const include = note === 'include';
  if (explicitEquality && include !== /[≤≥]/.test(operator)) return '';
  return /[≤<]/.test(operator) ? (include ? '≤' : '<') : (include ? '≥' : '>');
}

function numberValue(text: string): number {
  if (/\d/.test(text)) return Number(text.replaceAll(',', ''));
  let total = 0;
  let digit = 0;
  const factors = new Map([['十', 10], ['百', 100], ['千', 1000], ['万', 10000]]);
  for (const char of text.replaceAll('两', '二')) {
    const factor = factors.get(char);
    if (factor === undefined) {
      digit = '零一二三四五六七八九'.indexOf(char);
    } else {
      if (factor === 10000) total = (total + digit || 1) * factor;
      else total += (digit || 1) * factor;
      digit = 0;
    }
  }
  return total + digit;
}

const equivalences: Record<string, [string, number]> = {
  万元: ['元', 10000], 小时: ['毫秒', 3600000], 分钟: ['毫秒', 60000],
  秒: ['毫秒', 1000], s: ['毫秒', 1000], ms: ['毫秒', 1],
};

const boundaryNote = /^(?:以[上下]\s*)?\(([^()\r\n]{1,60})\)/;
const inclusionMark = /不?(?:包含|包括|含)|除外|排除|不计入/;
const repeatedValue = new RegExp('^(' + numberPattern.source + ')\\s*(' + unitPattern.source + ')?$', 'i');

function inclusion(note: RegExpExecArray | null, digits: string, unit: string): Inclusion {
  if (!note) return;
  const label = note[1].trim();
  const mark = inclusionMark.exec(label);
  if (!mark) return;
  if (mark.index && mark.index + mark[0].length !== label.length) return 'unknown';
  const value = label.replace(inclusionMark, '').trim();
  if (value && !/^(本数|临界值|等号)$/.test(value)) {
    const repeated = repeatedValue.exec(value);
    if (!repeated || numberValue(repeated[1]) !== numberValue(digits) ||
      (repeated[2] && repeated[2].toLowerCase() !== unit.toLowerCase())) return 'unknown';
  }
  return /^(?:不|排除|除外)/.test(mark[0]) ? 'exclude' : 'include';
}

function extractLimits(text: string): Limit[] {
  const found: Limit[] = [];
  let previousEnd = 0;
  let originPrefix = '';
  for (const match of text.matchAll(valuePattern)) {
    const [raw, lower, digits, rawUnit] = match;
    const start = match.index!;
    // A value inside the preceding inclusion note belongs to that boundary.
    if (start < previousEnd) continue;
    const prefix = text.slice(previousEnd, start);
    const origin = originPrefix;
    originPrefix = '';
    previousEnd = start + raw.length;
    const suffix = text.slice(previousEnd).trimStart();
    const note = boundaryNote.exec(suffix);
    const annotation = inclusion(note, digits, rawUnit);
    if (note && annotation) previousEnd = text.length - suffix.length + note[0].length;
    let operator: Operator = lower ? '' : operatorAt(prefix, suffix, annotation);
    // Ignore ordinary counters such as “一个入口”, “张三个人” and dates in meeting chatter.
    if (!operator && /^[一两]$/.test(digits) && /^(个|人|件|张|条|份|笔)$/.test(rawUnit)) continue;
    if (/^(年|月|日)$/.test(rawUnit) && !operator && !edit.test(prefix) && !/^内/.test(suffix)) continue;
    if (rawUnit === '次' && digits === '一' && suffix.startsWith('性')) continue;
    const unit = rawUnit.replace(/^个(?=工作日|自然日|小时|月)/, '').toLowerCase();
    const [base, factor] = equivalences[unit] ?? [unit, 1];
    let dimension = base;
    if (/^(毫秒|日|天|自然日|工作日|周|月|年)$/.test(base)) dimension = '时长';
    if (/^(kb|mb|gb)$/.test(base)) dimension = '容量';
    // A replacement like “上限由 7 天改为 14 天” should not turn the old limit into a test input.
    // A separate condition like “最多三次，时限改为 14 天” must survive.
    if (found.at(-1)?.dimension === dimension && origin && pausedEdit.test(prefix)) {
      // “由100元，调整为200元” is one replacement. Re-evaluate inclusion
      // against the new value, not any parenthetical on the old value.
      found.pop();
      if (!lower) operator = operatorAt(origin, suffix, annotation);
    } else if (found.at(-1)?.dimension === dimension && immediateEdit.test(prefix)) {
      const previous = found.pop()!;
      if (!operator && /上限|下限|最多|至少/.test(text.slice(0, start).split(',').pop()!)) operator = previous.operator;
    }
    if (!lower && /[由从]\s*$/.test(prefix)) originPrefix = prefix;
    for (const n of lower ? [lower, digits] : [digits]) {
      const value = numberValue(n) * factor;
      found.push({
        label: lower ? n + rawUnit : raw, unit, operator, dimension, value, base,
        key: `${operator}${Number.isFinite(value) ? value : n}${base}`,
      });
    }
  }
  return found;
}

type Intent = '新增' | '修改' | '删除' | '保留' | '待核对' | '';
const blockedChange = /(?:暂不|不再考虑|不打算|不建议|禁止|不能|不可|不得|不应该|不应|不准|不允许|请勿|无需|不要|不需要|不必|不)(?:再|擅自)?(?:新增|增加|上线|删除|取消|下线|移除|修改|调整|变更|改为|改成|改到|改至|更改|替换|放宽|收紧)/;

function intentOf(text: string): Intent {
  if (blockedChange.test(text)) return '待核对';
  if (/不变|沿用|保持原|维持原|照旧|继续保留/.test(text)) return '保留';
  if (edit.test(text)) return '修改';
  if (/下线|移除|废弃|废止|去掉|砍掉|不再支持|取消.{0,10}(限制|门槛|功能|入口|要求|校验|流程|审批|规则|上限)/.test(text)) return '删除';
  // Deleting a record or changing a password is a business action, not necessarily a scope change.
  if (/(^|本次|这次|计划|决定|需要|要|将)删除|删除.{0,10}(功能|入口|限制|规则|字段)/.test(text)
    && !/(不可|不得|禁止|不能|允许|支持|可以|权限|可)删除/.test(text)) return '删除';
  if (/新增(?!用户数)|新增支持|新加|新支持|增加.{0,12}(功能|入口|规则|字段|校验)|上线.{1,12}(功能|入口)/.test(text)) return '新增';
  if (/调整|变更|修改.{0,12}(规则|门槛|上限|下限|时限|限制|要求)|放宽|收紧/.test(text)) return '修改';
  return '';
}

function normalize(text: string): string {
  return text.normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim();
}

function unconfirmed(plain: string, intent: Intent): boolean {
  const { context: text, blocked, guarded } = sentenceStatus(plain);
  if (blocked || guarded || intent === '待核对' || /讨论|暂不/.test(text)) return true;
  // Distinguish withdrawing a decision from a business action such as “撤回退款申请”.
  return /(?:撤回|撤销|取消|收回|作废)了?$/.test(text) ||
    (/撤回|撤销|收回|作废/.test(text) && (!!intent || /决定|提案|提议|决议|方案|结论|变更/.test(text)));
}

// Keep names and business objects. Shared “用户可以…上限” or the same number alone cannot link evidence.
const common = /暂不|不再|不能|不允许|禁止|不可|应当|应该|必须|可以|允许|支持|需要|当时|当前|我们|本次|这次|确定|确认|决定|建议|计划|原来|以前|之前|现在|原有|默认|原先|原本|新增|增加|上线|删除|下线|移除|去掉|取消限制|取消上限|调整|改成|修改|改为|改到|变更|提升至|缩短至|延长至|申请|提交|操作|显示|限制|规则|入口|功能|需求|系统|用户|客户|业务|场景|流程|接口|数据|记录|字段|时间|时限|期限|周期|时长|超时|金额|额度|数量|阈值|范围|不少于|不低于|不超过|小于|大于|达到|超过|上限|下限|最高|最低|最多|至少|最大|最小|以上|以下|以内|单次|每次|每天|每日|每月|每笔|单笔|如果|否则|只能|仅限|需要|然后|[的是了由从将把对可为在有要和需与到已未应仅按限]/g;
const scopes = /(?:普通|白金|黄金|白银|青铜|铂金|钻石|黑金|金卡|银卡|付费|免费|高级|超级|非)?会员|普通用户|新用户|老用户|新客|老客|访客|游客|管理员|客服|商户|商家|个人|企业|vip|每月|每天|每日|单日|每次|单次|单笔|每笔|已支付|未支付|已发货|未发货|已完成|待审核|已审核|首单|线上|线下|境内|境外|工作日内|节假日/gi;
// Preserve identifiers independently of numeric thresholds. A generic refund
// rule cannot supply the previous value for a specific numbered product.
const objectId = /(产品|商品|套餐|方案|渠道|项目|型号|商户|门店|店铺|仓库|sku|spu|接口|模块|版本|合同|服务|客户|业务线)\s*(?:编号|代码|id)?\s*[:#-]?\s*([a-z0-9]+(?:[-_.][a-z0-9]+)*)/gi;
const numericQualifiers = /不(?:得|能|可)?(?:超过|低于|高于|小于|大于|少于)|等于|低于|高于|不足|不满/g;

const approvalClause = /(?:^|,)(?:已经|已)?(?:获(?:得)?批准|通过审批|审批通过|达成共识)(?=,|[。!;]|$)/g;

function termsOf(text: string): Set<string> {
  const primary = text.split(/,(?:否则|反之|不满足|其他情况|其余)/)[0].replace(approvalClause, ' ');
  const rest = primary.replace(valuePattern, ' ').replace(scopes, ' ').replace(numericQualifiers, ' ').replace(common, ' ');
  const terms = new Set<string>();
  for (const [part] of rest.matchAll(/[\p{Script=Han}]{2,}|[a-z][a-z0-9_-]+/gu)) {
    if (/^[a-z]/.test(part)) terms.add(part);
    else for (let i = 0; i < part.length - 1; i++) terms.add(part.slice(i, i + 2));
  }
  return terms;
}

function scopeOf(text: string): string {
  const keys = new Set((text.match(scopes) ?? []).map((s) => s.replace(/每天|单日/, '每日')
    .replace(/每次/, '单次').replace(/每笔/, '单笔')));
  // A vocabulary hit can be only the suffix of a qualified audience.
  // Keep the entire object so “非付费会员” cannot become “付费会员”.
  const audience = /(?:仅限|只限|限于|限定|[仅只]对|[仅只]?针对|面向|适用于|适用对象[:为]?)\s*([\p{Script=Han}a-z0-9_-]{0,30}?(?:会员|用户|客户|商户|访客|管理员|新客|老客))/gu;
  for (const match of text.matchAll(audience)) keys.add(match[1]);
  for (const [target] of text.matchAll(/(?:非|未)[\p{Script=Han}]{0,8}?(?:会员|用户|客户|商户|访客|管理员|新客|老客)/gu)) {
    keys.add(target);
  }
  for (const id of text.matchAll(objectId)) {
    if (/^\d+(?:\.\d+)?$/.test(id[2]) &&
      /^\s*(?:元|万元|天|小时|分钟|%|笔|个|件|次)/.test(text.slice(id.index! + id[0].length))) continue;
    keys.add(id[1] + '#' + id[2]);
  }
  // Keep identifiers even for newly named entities outside the vocabulary.
  // A value with a unit is a threshold, not an entity identifier.
  for (const [id] of text.replace(valuePattern, ' ').matchAll(/[a-z0-9]+(?:[-_.][a-z0-9]+)*/g)) {
    if (/\d/.test(id)) keys.add('#' + id);
  }
  return [...keys].sort().join('/');
}

// Retrieval drops frequent words such as 提交、申请、显示. Preserve them,
// negation and unfamiliar qualifiers in order for the final evidence check.
// Scope, numeric bounds and units are checked separately.
function businessKey(text: string): string {
  return text.replace(approvalClause, '').replace(valuePattern, '').replace(objectId, '')
    .replace(scopes, '').replace(/仅限|只限|仅对|只对|仅?适用于|只适用于|限于|限定/g, '')
    .replace(numericQualifiers, '').replace(/上限|下限|最多|至少|最高|最低|最大|最小|以上|以下|超过|大于|小于|[<>≤≥=]/g, '')
    .replace(edit, '').replace(/^(?:决定|确认|确定)/, '')
    .replace(/[\s,。;!:]/g, '').replace(/(?:由|从|为|是)$/, '');
}

const directions = /上传|下载|转入|转出|导入|导出|迁入|迁出|入库|出库|启用|停用|开启|关闭/g;

export interface Statement {
  text: string;
  ids: string[];
  terms: Set<string>;
  business: string;
  scope: string;
  limits: Limit[];
  intent: Intent;
  tentative: boolean;
  polarity: 'allow' | 'deny' | '';
}

function polarityOf(plain: string): Statement['polarity'] {
  const action = plain.replace(numericQualifiers, '');
  return /不得|不允许|不可|不支持|不能|禁止|拒绝|不准/.test(action) ? 'deny'
    : /允许|可以|支持|可(?!能)/.test(action) ? 'allow' : '';
}

function statement(text: string, id: string, heading = '', condition = ''): Statement {
  const original = normalize(text);
  const intent = intentOf(original);
  const tentative = unconfirmed(original, intent);
  // Normalize only this spoken wrapper, keeping the full quote and checking
  // qualification on the original. Other dates and negations stay intact.
  const comparison = text.normalize('NFKC').replace(
    /^关于([^,。;!?]+),\s*(?:今天)?决定\s*(?=改为|调整为|变更为|修改为)/, '$1',
  );
  const plain = normalize(comparison);
  const business = businessKey(plain);
  const polarity = polarityOf(plain);
  const terms = termsOf(plain);
  return {
    text: condition + text, ids: [id], limits: extractLimits(comparison),
    business: business || businessKey(heading),
    scope: scopeOf(normalize([heading, condition, plain].join(' '))),
    terms: terms.size || !heading ? terms : termsOf(normalize(heading)),
    intent, polarity, tentative,
  };
}

function sentences(text: string): string[] {
  return (text.match(/[^。；;！!？?\r\n]+[。；;！!？?]*/g) ?? []).map((s) => s.trim()).filter(Boolean);
}

function* topicalStatements(text: string, topic: string) {
  for (const sentence of sentences(text)) {
    if (!mentions(sentence, topic)) continue;
    // Do not borrow keywords from the next decision in a compound
    // sentence. Retain the same scope and approval boundaries as the timeline.
    const parts = topic.trim() && /[,，]/.test(sentence) ? [...decisionPhrases(sentence, '')] : [];
    if (parts.length < 2) yield sentence;
    else for (const part of parts) if (mentions(part.quote, topic)) yield part.quote;
  }
}

function relevant(s: Statement): boolean {
  // Never generate a test case from a standalone editing verb with no object.
  if (/^[嗯呃哦啊，,\s]*(?:新增|调整|修改|删除|变更)(?:的|了)?[，,。；;！!？?\s]*$/.test(s.text)) return false;
  if (/下次开会|今天讨论|明天讨论|今天先到|听得到|听得见|明天会议/.test(s.text) && !s.intent && !s.limits.length) return false;
  if (s.intent) return true;
  if (/上限|下限|最多|最少|至少|不超过|超过|以上|以下|以内|不低于|大于|小于|时限|期限|阈值|[<>≤≥]|必须|仅限|只能|需要|应当|不得|禁止|重试|幂等|权限|否则|如果|失败时|超时后/.test(s.text)) return true;
  if (s.terms.size === 0) return false;
  if (s.polarity || /审批|校验|拦截|脱敏|必填|选填|不再|自动|强制|默认|启用|关闭|禁用|按.+计算/.test(s.text)) return true;
  return s.limits.length > 0 && /退款|支付|导[入出]|金额|数量|费率|时长|有效期|限额|过期|截止|超时|限[制定]|可用|为|内/.test(s.text);
}

export function requirements(current: readonly Speech[], topic: string): Statement[] {
  const unique = new Map<string, Statement>();
  for (const speech of current) {
    if (!speech.id) continue;
    for (const text of topicalStatements(speech.text, topic)) {
      const plain = normalize(text);
      const key = plain.replace(/[。!;]+$/, '');
      const prior = unique.get(key);
      if (prior) {
        if (!prior.ids.includes(speech.id)) prior.ids.push(speech.id);
      } else {
        const s = statement(text, speech.id);
        if (relevant(s)) unique.set(key, s);
      }
    }
  }
  return [...unique.values()];
}

function compatible(a: Statement, b: Statement): boolean {
  if (!a.business || !b.business || a.scope !== b.scope || a.polarity !== b.polarity) return false;
  if (a.limits.length !== b.limits.length || a.limits.some((l, i) => {
    const r = b.limits[i];
    // Multiple numbers may also be preconditions. Do not guess which one changed.
    return l.dimension !== r.dimension || !!l.operator !== !!r.operator || oppositeBounds(l.operator, r.operator)
      || (a.limits.length > 1 && l.key !== r.key);
  })) return false;
  return true;
}

const restriction = /仅(?:会员|新客|老客|限|供|面向)|适用(?=会员|新客|老客|用户|访客|非会员)|[仅只](?:限|适用|在|对|针对|面向|供|向)|限于|限定|适用(?:于|对象|范围|条件|地区|区域|时间)|前提|专享|专属|地区|地域|期间|时段|限时|特定|试点|灰度|(?:^|[\s:›/>(])限(?!额|制|期)/;
const disqualified = /已撤回|已作废|已失效|已撤销|废止|废弃|废除|作废条款|撤回的|无效条款|反例|草案|不再生效|不生效|未生效|另有规定/;
const exception = /除外|除非|例外|不(?:适用|包括|包含|面向|针对|开放|可用|可享|享受|适合)|不可(?:使用|办理|申请)|排除|另行计算|不含(?:节假日|周末|法定|工作日)/;
const inactive = /(?:现已|已经|正式|已|被|均|都){0,3}(?:撤回|撤销|作废|废止|废除|废弃|失效|取消|不再执行|不执行|停止执行|暂不执行|不再生效|尚未生效|未生效|暂不生效|不生效|无效)了?/;
const prefixStatus = new RegExp('^' + inactive.source);
const suffixStatus = new RegExp(inactive.source + '$');

// Parse either word order once, before making direct or weak candidates.
// An empty target means the note cannot be attached to one specific rule.
function withdrawnTarget(plain: string): string | undefined {
  const raw = plain.replace(/[。!;]+$/, '');
  const target = raw.replace(prefixStatus, '').replace(suffixStatus, '');
  if (target === raw) return;
  return target.replace(/^[,:\s]+|[,\s]+$/g, '').replace(/的?(?:决定|规则|条款|决议|规定|方案)$/, '').trim();
}

function detachedScope(text: string): boolean {
  // A minimum spend or a date in a separate qualifier is not a standalone
  // business rule. Do not lose it simply because it contains a measurement.
  return restriction.test(text) && !intentOf(text) && (!hasValue.test(text) || !operation.test(text));
}

// A known audience alone cannot account for extra conditions such as
// “仅限会员且已签约”. Keep only restrictions fully represented by scopeOf.
function unknownRestriction(text: string): boolean {
  const marker = restriction.exec(text);
  if (!marker) return false;
  const clause = text.slice(marker.index);
  return hasValue.test(clause) || !scopeOf(clause) || !/^(?:生效|开放|有效)?$/.test(businessKey(clause));
}

// Only a leading, separated list marker is formatting. Keep dotted versions,
// numeric object IDs and the exact quoted text, even when a rule is revoked.
const listItem = /^([1-9]\d{0,2})[.)]\s+(?=\p{Script=Han})/u;
function documentClause(text: string) {
  return normalize(text).replace(listItem, '');
}

interface DocumentRule extends Statement {
  source: Baseline;
  sentence: number;
}

function documentOrder(a: Baseline, b: Baseline): number {
  return a.kbId.localeCompare(b.kbId) || a.docId.localeCompare(b.docId) || a.version.localeCompare(b.version)
    || (a.chunkIndex ?? 0) - (b.chunkIndex ?? 0) || a.id.localeCompare(b.id);
}

// Only adjacent, verified chunks share context. Older standalone callers
// without an index supply self-contained extracts, never an implicit order.
function* documentSections(baseline: readonly Baseline[]) {
  let sections: Baseline[][] = [];
  for (const source of [...baseline].sort(documentOrder)) {
    if (!source.id || !source.version.trim()) continue;
    const section = sections.at(-1);
    const prior = section?.at(-1);
    if (prior && (prior.kbId !== source.kbId || prior.docId !== source.docId || prior.version !== source.version
      || prior.chunkIndex === undefined || source.chunkIndex !== prior.chunkIndex + 1)) {
      yield* sections;
      sections = [];
    }
    if (!sections.length || !section || (source.heading && source.heading !== section[0].heading)) sections.push([source]);
    else section.push(source);
    // A new heading can introduce a note referring to earlier sections.
    // Keep later independent sections and never cross a version boundary.
    if (sections.length > 1 && (refersBack(source.heading) || sentences(source.text).some(refersBack))) {
      sections = [sections.at(-1)!];
    }
  }
  yield* sections;
}

const operation = /查询|退款|提现|支付|付款|报销|开票|发货|签收|下单|退货|入账|上传|下载|转入|转出|导入|导出/;
const reference = /^(?:上述|以上|以下|前述|这些|该|此|这项|本组|本节|本章|前一条|原条款|全部|所有|整组)|^(?:本|原|前|这|那)(?:项|条|项规则|条规则)?$/;
const statusNote = /^(?:附注|备注|尾注|注|说明)\s*:\s*/;

function refersBack(text: string): boolean {
  const plain = documentClause(text).replace(statusNote, '').replace(prefixStatus, '');
  return /^(?:上述|以上|前述|这些|该|此|这项|前一条|原条款|全部|所有|整组)/.test(plain) &&
    (restriction.test(plain) || disqualified.test(plain) || exception.test(plain) ||
      inactive.test(normalize(text)) || /暂不/.test(plain));
}

// A sentence break never ends an exception. A named, local exception
// permits a named sibling list item or a different explicit operation.
function exceptionTerms(plain: string, item: string | undefined) {
  const subject = /^([\p{Script=Han}a-z0-9_-]+?)不(?:适用|包括|包含|面向|开放)/u.exec(plain)?.[1];
  if (!subject || reference.test(subject) || (!item && !operation.test(subject))) return;
  const terms = termsOf(subject);
  if ([...terms].some(term => !genericTerm.test(term))) return terms;
}

function* eligibleRules(section: Baseline[]): Generator<DocumentRule> {
  const heading = documentClause(section[0].heading);
  const actions = heading.match(directions) ?? [];
  const polarity = polarityOf(heading);
  if (unconfirmed(heading, '') || disqualified.test(heading) || /撤回|撤销|作废|未生效|待批准|未获批/.test(heading) || exception.test(heading) ||
      unknownRestriction(heading) || /签约|签署|认证|已开通|未开通|且|并且|满足|条件为/.test(heading)) return;
  const lines = section.flatMap(source => sentences(source.text).map((text, i) => {
    const original = normalize(text);
    return {
      source, text, sentence: i + 1, item: listItem.exec(original)?.[1],
      plain: original.replace(listItem, '').replace(statusNote, ''),
    };
  }));
  const withdrawn = new Set<string>();
  for (const { plain } of lines) {
    // A trailing group note can invalidate earlier chunks too. If the
    // pointer is ambiguous, no clause in this section is safe to cite.
    if (reference.test(plain) &&
      (restriction.test(plain) || disqualified.test(plain) || exception.test(plain)
        || inactive.test(plain) || /暂不/.test(plain))) return;
    const target = withdrawnTarget(plain);
    if (target === undefined) continue;
    if (!target || reference.test(target)) return;
    withdrawn.add(target);
  }
  // Look up prefixes by distinct length, not once per withdrawal per line.
  const lengths = [...new Set([...withdrawn].map(target => target.length))];
  let condition = '';
  let conditionKey = '';
  const conditionIds = new Set<string>();
  const excluded = new Set<string>();
  let exceptionItem: string | undefined;
  for (let i = 0; i < lines.length; i++) {
    const { source, text, plain, sentence, item } = lines[i];
    const next = lines[i + 1]?.plain ?? '';
    if (!hasValue.test(plain) && exception.test(plain)) {
      const terms = exceptionTerms(plain, item);
      if (!terms?.size) return;
      exceptionItem = item;
      for (const term of terms) excluded.add(term);
      continue;
    }
    if (!hasValue.test(plain) && scopeOf(plain) && unconfirmed(plain, '')) return;
    if (detachedScope(plain)) {
      if (unknownRestriction(plain) || condition.length + text.length > 300) return;
      condition += text;
      conditionKey += plain;
      conditionIds.add(source.id);
      continue;
    }
    if (lengths.some(n => n <= plain.length && withdrawn.has(plain.slice(0, n)) &&
      /^(?:为|是|改为|调整为|变更为|明确|明文|具体|书面|[0-9。!;]|$)/.test(plain.slice(n).trimStart())) ||
      disqualified.test(plain) || exception.test(plain) || exception.test(next) || /^(?:但|不过|然而)/.test(next)) continue;
    const suffix = detachedScope(next) ? lines[i + 1] : undefined;
    if (suffix && (i + 2 < lines.length || unknownRestriction(next))) continue;
    const s = statement(plain + (suffix ? next : ''), source.id, heading, conditionKey);
    const sibling = item && exceptionItem && item !== exceptionItem;
    if (excluded.size && ((!sibling && !operation.test(s.business)) || [...s.terms].some(term => excluded.has(term)))) continue;
    if ((polarity && polarity !== s.polarity) || actions.some(action => !s.business.includes(action))) continue;
    if (s.tentative || (!s.limits.length && !s.polarity && !s.intent &&
      !/必须|仅限|只能|需要|应当|必填|选填|默认|自动|校验|审批|脱敏|启用|禁用|要求|不可|关闭/.test(text))) continue;
    const ids = new Set(conditionIds);
    ids.add(source.id);
    if (suffix) ids.add(suffix.source.id);
    yield { ...s, text: condition + text + (suffix?.text ?? ''), ids: [...ids], source, sentence };
  }
}

const MAX_EXAMINED = 128;
const MAX_MATCHES = 8;
const MAX_QUOTED = 2400;

const genericTerm = /^(订单|管理|导出|导入|查看|查询|服务|页面|通知|信息|状态|设置|文件|批量|结果|请求|处理|校验)$/;
const MAX_LEADS = 3;

export interface LookupResult {
  matches: DocumentRule[];
  weak: Finding[];
  reason: string;
  limited: boolean;
}

function empty(reason: string, limited = false): LookupResult {
  return { matches: [], weak: [], reason, limited };
}

function citationLimit(rows: DocumentRule[]): string {
  if (rows.reduce((n, row) => n + row.ids.length, 0) > MAX_MATCHES) return '可引用条款超过 ' + MAX_MATCHES + ' 条。';
  if (rows.reduce((n, row) => n + row.text.length, rows.length - 1) > MAX_QUOTED) return '引用原文超过 ' + MAX_QUOTED + ' 字。';
  return '';
}

interface Lead {
  row: DocumentRule;
  term: string;
  score: number;
}

// Only reporting words at a numeric assignment can be discounted when
// checking the object of a lead. They still count in lexical similarity.
function leadSubject(rule: Statement) {
  return rule.limits.length ? rule.business.replace(/(?:书面)?(?:明确|明文|具体)(?:规定|约定|设定|标明|注明)$/, '') : rule.business;
}

function rankedLeads(leads: Lead[]): LookupResult {
  const grouped = new Map<string, Lead>();
  for (const lead of leads) {
    const { row } = lead;
    const { kbId, docId, version } = row.source;
    const key = JSON.stringify([kbId, docId, version, row.text]);
    const prior = grouped.get(key);
    if (!prior) grouped.set(key, { ...lead, row: { ...row, ids: [...row.ids] } });
    else for (const id of row.ids) if (!prior.row.ids.includes(id)) prior.row.ids.push(id);
  }
  // Insertion order is documentOrder followed by the original sentence
  // position. Stable sorting preserves both for equal scores.
  const top = [...grouped.values()].sort((a, b) => b.score - a.score).slice(0, MAX_LEADS);
  const limit = citationLimit(top.map(lead => lead.row));
  if (limit) return empty(limit, true);
  const weak = top.map(({ row, term }): Finding => {
    const { filename, version, chunkIndex } = row.source;
    const chunk = chunkIndex === undefined ? '' : ' · 第 ' + (chunkIndex + 1) + ' 段';
    return {
      title: '可能相关，需核对', level: 'review', sourceIds: row.ids,
      detail: filename + ' ' + version + chunk + ' · 第 ' + row.sentence + ' 句。“' + row.text +
        '” 与本次需求都有“' + term + '”，词项重合不足，不能直接引用。',
    };
  });
  return { matches: [], weak, reason: '', limited: false };
}

export function baselineLookup(baseline: readonly Baseline[], current: Statement[]) {
  // Partition by scope before searching to avoid a cross product on common
  // words. A 129th entry means the whole lookup must fail closed.
  const index = new Map<string, Map<string, DocumentRule[]>>();
  let hasRules = false;
  for (const s of current) {
    const byTerm = index.get(s.scope) ?? new Map<string, DocumentRule[]>();
    for (const term of s.terms) if (!byTerm.has(term)) byTerm.set(term, []);
    index.set(s.scope, byTerm);
  }
  for (const section of documentSections(baseline)) {
    for (const s of eligibleRules(section)) {
      hasRules = true;
      const byTerm = index.get(s.scope);
      if (!byTerm) continue;
      for (const term of s.terms) {
        const entries = byTerm.get(term);
        if (entries && entries.length <= MAX_EXAMINED) entries.push(s);
      }
    }
  }
  return (s: Statement): LookupResult => {
    if (!hasRules) return empty('所选文档中没有合格的有效条款。');
    const examined = new Set<DocumentRule>();
    const byTerm = index.get(s.scope);
    for (const term of s.terms) {
      for (const candidate of byTerm?.get(term) ?? []) {
        examined.add(candidate);
        if (examined.size > MAX_EXAMINED) return empty('待检查候选超过 ' + MAX_EXAMINED + ' 条。', true);
      }
    }
    if (!examined.size) return empty('适用范围内的条款没有共同词项。');
    const candidates: DocumentRule[] = [];
    const leads: Lead[] = [];
    let named = false;
    let sparse = false;
    let close = false;
    const ordered = [...examined].sort((a, b) => documentOrder(a.source, b.source) || a.sentence - b.sentence);
    for (const row of ordered) {
      const overlap = [...row.terms].filter(term => s.terms.has(term));
      const term = overlap.find(t => !genericTerm.test(t));
      if (!term) continue;
      named = true;
      if (!compatible(s, row)) continue;
      const total = row.terms.size + s.terms.size;
      if (overlap.length * 3 >= total) {
        close = true;
        if (s.business === row.business) candidates.push(row);
      } else {
        sparse = true;
        if (!s.tentative && leadSubject(s) && leadSubject(s) === leadSubject(row)) {
          leads.push({ row, term, score: overlap.length / total });
        }
      }
    }
    const sameUnits = (row: DocumentRule) => row.limits.every((limit, i) => limit.base === s.limits[i].base);
    const direct = candidates.filter(sameUnits);
    if (!direct.length) {
      if (leads.length) {
        // Eliminating an incompatible unit must not resolve a version conflict.
        const versions = new Map<string, string>();
        for (const { source } of [...candidates, ...leads.map(l => l.row)]) {
          if (versions.has(source.filename) && versions.get(source.filename) !== source.version) {
            return empty('同名文档存在多个版本，无法确定适用版本。');
          }
          versions.set(source.filename, source.version);
        }
        const compatibleLeads = leads.filter(l => sameUnits(l.row));
        if (compatibleLeads.length) return rankedLeads(compatibleLeads);
      }
      if (!named) return empty('仅有通用词重合，无法确定业务对象。');
      if (sparse && !close && !leads.length) return empty('有相同词项，但重合不足以确认是同一条规则。');
      return empty('未能核对一致的业务对象、动作、限制条件和单位。');
    }
    const matches: DocumentRule[] = [];
    for (const candidate of candidates) {
      // A competing edition of the same document with an incompatible
      // unit is a visible conflict, never evidence by itself.
      if (!direct.includes(candidate) && !direct.some(({ source }) =>
        source.filename === candidate.source.filename && source.version !== candidate.source.version)) continue;
      if (matches.some(m => m.text === candidate.text && m.source.id === candidate.source.id)) continue;
      matches.push(candidate);
    }
    const limit = citationLimit(matches);
    return limit ? empty(limit, true) : { matches, weak: [], reason: '', limited: false };
  };
}
