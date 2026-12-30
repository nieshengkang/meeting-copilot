/**
 * Deterministic R&D impact assessment & non-proof boundary engine for Wave 31 Batch III (M31-FE-003).
 *
 * Pure TypeScript — zero Node/FS/Electron imports, zero network calls, zero DOM/storage writes.
 * Preserves Wave 29/31 Batch II modules (`clauses.ts`, `scenarios.ts`, `testCases.ts`, `testEvidence.ts`)
 * as 100% read-only upstream dependencies.
 *
 * Guarantees (`CCR-039 DESKTOP_MATERIAL_AND_CHECKS.md §3` & `W31-06-01..04`):
 * - Closed 3 impact categories: `timeout_constant | payment_status_query | inventory_release`.
 * - Fixed disclaimer constant: `IMPACT_NON_PROOF_DISCLAIMER = '代码行存在不证明已在生产被调用'`.
 * - Parallel 3-column output per category: `ruleBasis` / `observedEvidence` / `toVerify`.
 * - Strict downgrade:
 *   - `inCommentOrString === true` -> `'weak_hint'` (`弱提示（注释/字符串出现词项）`), never valid evidence.
 *   - Unrelated object / same-name unrelated file / missing target association -> `'unlocated'`
 *     (`未确认与目标对象关联` / `未定位实现证据`), retaining ZERO prior line numbers or snippets.
 *   - Absent bridge / unrequested / declined / revoked / stale -> `'no_code_mode'` with full
 *     business verification checklist and ZERO code snippets or line numbers.
 */

import type {
  AgentMaterialCategory,
  AgentMaterialMatchedFile,
  AgentMaterialMatchEntry,
} from '../../types/bridge';
import type { DraftVersion } from './scenarios';
import type { AcceptanceTestCase } from './testCases';
import {
  dedupeDirectEvidenceRefs,
  isDirectEvidenceRefValid,
  isEvidenceRefReachable,
  normalizeDirectEvidenceRef,
  type DirectEvidenceRef,
  type ThreeWayEvidenceContext,
} from './testEvidence';

export const IMPACT_CATEGORIES = [
  'timeout_constant',
  'payment_status_query',
  'inventory_release',
] as const satisfies readonly AgentMaterialCategory[];

export type ImpactCategory = AgentMaterialCategory;

export const IMPACT_NON_PROOF_DISCLAIMER = '代码行存在不证明已在生产被调用' as const;

export const IMPACT_MAX_MATCHES_PER_FILE = 3;
export const IMPACT_MAX_CONTEXT_LINES = 3;
export const IMPACT_MAX_WINDOW_LINES = 7;
export const IMPACT_MAX_SNIPPET_CHARS = 1_200;

// Escaped forbidden phrases so source/outputs never embed literal production-proof claims.
const FORBIDDEN_IMPACT_CLAIM_RE =
  /\u8c03\u7528\u94fe\u5df2\u6838\u5b9e|\u5df2\u4e0a\u7ebf|\u771f\u5b9e\u8c03\u7528\u94fe\u5df2\u6838\u5b9e|\u5df2\u5728\u751f\u4ea7\u8c03\u7528/;

export type ImpactMaterialStatus =
  | 'unavailable'
  | 'unrequested'
  | 'authorized'
  | 'denied'
  | 'revoked'
  | 'stale';

export type ImpactClearReason = 'revoked' | 'stale' | 'no_permission';

export type ImpactVerificationDimension =
  | '生产调用入口'
  | '异步回调事务一致性'
  | '特性开关与灰度配置';

export interface TargetObjectScope {
  /** Domain tokens expected inside code snippet to confirm target object association. */
  readonly requiredObjectTokens?: readonly string[];
  /** Custom tokens identifying unrelated business objects or modules to reject. */
  readonly excludedObjectTokens?: readonly string[];
  /** Optional allowlist of authorized `materialRef`s expected for this scope. */
  readonly expectedMaterialRefs?: readonly string[];
  /** Optional map of `displayName` -> expected `materialRef` to catch same-name file swaps. */
  readonly expectedMaterialRefByName?: Readonly<Record<string, string>>;
  /** Optional `materialRef`s explicitly revoked or marked unrelated. */
  readonly rejectedMaterialRefs?: readonly string[];
  /** Optional explicit per-file association override (`materialRef` -> associated boolean). */
  readonly fileAssociationOverrides?: Readonly<Record<string, boolean>>;
}

export interface AssociationCheckResult {
  readonly associated: boolean;
  readonly reason:
    | 'ok'
    | 'invalid_ref'
    | 'rejected_ref'
    | 'same_name_mismatch'
    | 'unrelated_object_token'
    | 'missing_target_object_context';
  readonly detail: string;
}

export interface ImpactRuleBasis {
  readonly category: AgentMaterialCategory;
  readonly categoryLabel: string;
  readonly summary: string;
  readonly draftVersion: DraftVersion;
  readonly directRefs: readonly DirectEvidenceRef[];
  readonly missingRuleNotes: readonly string[];
  readonly relatedCaseIds: readonly string[];
}

export interface ImpactLocatedMatch {
  readonly materialRef: string;
  readonly displayName: string;
  readonly lineNumber: number;
  readonly startLine: number;
  readonly endLine: number;
  readonly snippet: string;
}

export type ImpactObservedEvidence =
  | {
      readonly status: 'located';
      readonly isValidCodeEvidence: true;
      readonly statusLabel: '已定位代码片段（非调用证明）';
      readonly matches: readonly ImpactLocatedMatch[];
      readonly ignoredWeakHintCount: number;
      readonly rejectedUnrelatedCount: number;
    }
  | {
      readonly status: 'weak_hint';
      readonly isValidCodeEvidence: false;
      readonly statusLabel: '弱提示（注释/字符串出现词项）';
      readonly detail: string;
      readonly hintFileCount: number;
    }
  | {
      readonly status: 'unlocated';
      readonly isValidCodeEvidence: false;
      readonly statusLabel: '未确认与目标对象关联' | '未定位实现证据';
      readonly reasonCode: 'unrelated_object_or_file' | 'no_matching_line';
      readonly detail: string;
      readonly rejectedCandidateCount: number;
    }
  | {
      readonly status: 'no_code_mode';
      readonly isValidCodeEvidence: false;
      readonly statusLabel: '无代码业务检查模式';
      readonly reason: ImpactClearReason | 'unrequested' | 'unavailable';
      readonly detail: string;
    };

export interface ImpactVerificationItem {
  readonly id: string;
  readonly dimension: ImpactVerificationDimension;
  readonly title: string;
  readonly detail: string;
}

export interface ImpactCategoryAssessment {
  readonly category: AgentMaterialCategory;
  readonly ruleBasis: ImpactRuleBasis;
  readonly observedEvidence: ImpactObservedEvidence;
  readonly toVerify: readonly ImpactVerificationItem[];
}

export interface ImpactAssessmentSummary {
  readonly totalCategories: number;
  readonly locatedCount: number;
  readonly weakHintCount: number;
  readonly unlocatedCount: number;
  readonly noCodeCount: number;
  readonly authorizedFileCount: number;
}

export interface EvaluateImpactAssessmentInput {
  readonly evidenceContext?: ThreeWayEvidenceContext;
  readonly cases?: readonly AcceptanceTestCase[];
  readonly draftVersion?: DraftVersion;
  readonly snapshotKey?: string;
  readonly materialStatus: ImpactMaterialStatus;
  readonly matchedFiles?: readonly AgentMaterialMatchedFile[];
  readonly targetObjectScope?: TargetObjectScope;
  readonly categories?: readonly AgentMaterialCategory[];
}

export interface ImpactAssessmentResult {
  readonly disclaimer: typeof IMPACT_NON_PROOF_DISCLAIMER;
  readonly draftVersion: DraftVersion;
  readonly snapshotKey?: string;
  readonly materialStatus: ImpactMaterialStatus;
  readonly hasCodeEvidence: boolean;
  readonly authorizedDisplayNames: readonly string[];
  readonly items: readonly ImpactCategoryAssessment[];
  readonly summary: ImpactAssessmentSummary;
}

interface CategoryMetadata {
  readonly label: string;
  readonly shortBusinessCue: string;
  readonly verificationChecklist: readonly ImpactVerificationItem[];
}

const CATEGORY_METADATA: Record<AgentMaterialCategory, CategoryMetadata> = {
  timeout_constant: {
    label: '期限常量',
    shortBusinessCue: '核查普通 30 分钟 / 秒杀 15 分钟阈值、起算点与比较符',
    verificationChecklist: [
      {
        id: 'verify-timeout-entry',
        dimension: '生产调用入口',
        title: '核查线上超时调度实际读取的阈值入口',
        detail:
          '确认线上定时扫单任务或延迟消息消费者实际加载该常量或配置项，排除另一份配置覆盖或旧脚本旁路。',
      },
      {
        id: 'verify-timeout-tx',
        dimension: '异步回调事务一致性',
        title: '核查计时起点、比较边界与支付回调并发锁',
        detail:
          '核对是否严格自下单创建起（order_created）按 >= 15m/30m 边界判定，以及与支付异步回调并发到达时的行锁与幂等状态流转。',
      },
      {
        id: 'verify-timeout-flag',
        dimension: '特性开关与灰度配置',
        title: '核查秒杀活动隔离开关与存量订单切换配置',
        detail:
          '核对 15 分钟规则仅对本次秒杀生效的开关条件、配置中心动态值覆盖，以及活动前存量未付订单的灰度切换策略。',
      },
    ],
  },
  payment_status_query: {
    label: '关单前先查支付',
    shortBusinessCue: '核查关单前强制查单、已付保护与未知支付重试规则',
    verificationChecklist: [
      {
        id: 'verify-payment-entry',
        dimension: '生产调用入口',
        title: '核查关单主链路与补偿任务是否必经查单步骤',
        detail:
          '确认生产关单入口、重试任务及人工兜底路径在关闭订单前均强制调用支付状态查询，不存在跳过查单的旁路分支。',
      },
      {
        id: 'verify-payment-tx',
        dimension: '异步回调事务一致性',
        title: '核查回调延迟已付款优先保护与未知态重试边界',
        detail:
          '确认查到支付成功（paid）立即终止关单并保留订单；若查询仍为处理中（payment_unknown）不得直接关单，须核对重试次数、间隔与事务一致性。',
      },
      {
        id: 'verify-payment-flag',
        dimension: '特性开关与灰度配置',
        title: '核查支付查询降级开关与渠道超时配置',
        detail:
          '核对关单前查单开关、支付渠道超时熔断降级策略及灰度配置，防止降级开关误关导致跳过查单直接关闭订单。',
      },
    ],
  },
  inventory_release: {
    label: '关单后释放库存',
    shortBusinessCue: '核查关单成功与释放库存的先后顺序及补偿一致性',
    verificationChecklist: [
      {
        id: 'verify-inventory-entry',
        dimension: '生产调用入口',
        title: '核查释放库存是否仅在确认关单成功后触发',
        detail:
          '确认库存释放函数仅挂载在订单状态成功流转为关闭之后的生产调用入口，且未付款拦截与已支付保护路径不会误触释库存。',
      },
      {
        id: 'verify-inventory-tx',
        dimension: '异步回调事务一致性',
        title: '核查关单与释库存事务边界及重复消息幂等',
        detail:
          '确认关单成功但释放库存失败时的异步补偿/本地消息表一致性、释放时效（立即或异步队列）以及重复回调时的幂等防超放。',
      },
      {
        id: 'verify-inventory-flag',
        dimension: '特性开关与灰度配置',
        title: '核查秒杀活动库存池隔离与灰度回滚开关',
        detail:
          '核对本次秒杀活动独立库存回补开关与灰度配置，避免普通订单或存量订单按活动库存策略误释放。',
      },
    ],
  },
};

const UNRELATED_OBJECT_FILE_RE =
  /(?:coupon|voucher|red_?packet|points_?(?:account|balance|service|timeout|expire|release)|loyalty|gift_?card|invoice|shipment|logistics|waybill|shopping_?cart|sms_?code|captcha|banner|telemetry|health_?check|unrelated)/i;

const UNRELATED_OBJECT_CODE_RE =
  /\b(?:coupon|voucher|red_?packet|loyalty|gift_?card|invoice|shipment|logistics|waybill|sms_?code|captcha|refund|withdraw|recharge|subscription|membership|booking|warehouse|parking|hotel|flight|ticket)[A-Za-z0-9_]*\b|\bpoints\b|\bpoints_?(?:account|balance|timeout|expire|stock|status|ttl|release)\b|\b(?:shopping_?cart|cart_?(?:item|timeout|expire|stock))\b|\b(?:modal|dialog|drawer|popup|toast|tooltip)_?(?:timeout|close|ttl|delay|expire)\b|\bclose_?(?:modal|dialog|drawer|socket|connection|stream|tab|window)\b|\b(?:expire|close|timeout|release|query|check)_?(?:session|coupon|voucher|points|invoice|gift_?card|cart|ticket|banner|modal|dialog|socket|cache|booking|warehouse|parking)[A-Za-z0-9_]*\b|\b(?:session|jwt|auth_?token|login_?token|cookie|cache|redis|memcached|http|grpc|rpc|socket|websocket|db_?pool|connection_?pool|health_?check|heartbeat|rate_?limit|report_?export)_?(?:timeout|ttl|expire|expiration|delay|job)\b|\b(?:unrelated|other_?domain|non_?order|demo_?stub)\b|优惠券|代金券|红包|积分|礼品卡|发票|物流|运单|购物车|验证码|广告|报表|退款|提现|充值|会员订阅/i;

const TARGET_ORDER_CONTEXT_RE =
  /\border_?(?:ids?|no|num(?:ber)?|stat(?:us|e)|type|info|detail|record|entity|service|repo|model|dto|stock|created?)\b|\border_?(?:timeout|expire|expiration|ttl|deadline)[A-Za-z0-9_]*\b|\b(?:close|cancel|expire|unpaid|seckill|normal|stock|trade|paid|keep|is)_?(?:unpaid_?|expired_?|seckill_?|normal_?|stock_?)?orders?(?:_?(?:expired|timeout|status|state|type|ids?|no))?\b|\bseckill[A-Za-z0-9_]*\b|\bflash_?sale[A-Za-z0-9_]*\b|\btrade_?orders?[A-Za-z0-9_]*\b|订单|下单|关单|秒杀/i;

export function getImpactCategoryMeta(category: AgentMaterialCategory): {
  readonly label: string;
  readonly shortBusinessCue: string;
} {
  const entry = CATEGORY_METADATA[category];
  return { label: entry.label, shortBusinessCue: entry.shortBusinessCue };
}

export function containsForbiddenImpactClaim(text: string): boolean {
  return FORBIDDEN_IMPACT_CLAIM_RE.test(text);
}

export function isAgentMaterialBridgeAvailable(win?: {
  copilotBridge?: { agentMaterial?: { pick?: unknown } };
}): boolean {
  const target =
    win ??
    (typeof globalThis !== 'undefined'
      ? (globalThis as { window?: { copilotBridge?: { agentMaterial?: { pick?: unknown } } } }).window
      : undefined);
  return typeof target?.copilotBridge?.agentMaterial?.pick === 'function';
}

export function resolveMaterialStatusFromBridge(
  bridgeAvailable: boolean,
  currentStatus?: ImpactMaterialStatus,
): ImpactMaterialStatus {
  if (!bridgeAvailable) return 'unavailable';
  return currentStatus ?? 'unrequested';
}

export function sanitizeMaterialDisplayName(rawDisplayName: string): string {
  const normalized = rawDisplayName.replace(/\\/g, '/').trim();
  const segments = normalized.split('/').filter((seg) => seg.length > 0 && seg !== '.' && seg !== '..');
  const leaf = segments[segments.length - 1] ?? '';
  const cleaned = leaf.replace(/^[A-Za-z]:/, '').trim();
  return cleaned || 'authorized-file';
}

function truncateUtf16Safe(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  let end = maxChars;
  const last = text.charCodeAt(end - 1);
  if (last >= 0xd800 && last <= 0xdbff) {
    end -= 1;
  }
  return text.slice(0, end);
}

function stripCommentsFromSnippet(text: string): string {
  const out: string[] = [];
  const n = text.length;
  let i = 0;
  let state:
    | { kind: 'code' }
    | { kind: 'line_comment' }
    | { kind: 'block_comment' }
    | { kind: 'single' }
    | { kind: 'double' }
    | { kind: 'triple_single' }
    | { kind: 'triple_double' }
    | { kind: 'template' } = { kind: 'code' };
  const templateBraceStack: number[] = [];

  const pushNeutral = (ch: string) => {
    out.push(ch === '\n' || ch === '\r' ? ch : ' ');
  };

  while (i < n) {
    const ch = text[i]!;
    const next = i + 1 < n ? text[i + 1]! : '';
    const next2 = i + 2 < n ? text[i + 2]! : '';

    if (state.kind === 'code') {
      if (ch === '/' && next === '/') {
        out.push(' ', ' ');
        state = { kind: 'line_comment' };
        i += 2;
        continue;
      }
      if (ch === '/' && next === '*') {
        out.push(' ', ' ');
        state = { kind: 'block_comment' };
        i += 2;
        continue;
      }
      if (ch === '#') {
        out.push(' ');
        state = { kind: 'line_comment' };
        i += 1;
        continue;
      }
      if (ch === "'" && next === "'" && next2 === "'") {
        out.push(' ', ' ', ' ');
        state = { kind: 'triple_single' };
        i += 3;
        continue;
      }
      if (ch === '"' && next === '"' && next2 === '"') {
        out.push(' ', ' ', ' ');
        state = { kind: 'triple_double' };
        i += 3;
        continue;
      }
      if (ch === "'") {
        out.push(' ');
        state = { kind: 'single' };
        i += 1;
        continue;
      }
      if (ch === '"') {
        out.push(' ');
        state = { kind: 'double' };
        i += 1;
        continue;
      }
      if (ch === '`') {
        out.push(' ');
        state = { kind: 'template' };
        i += 1;
        continue;
      }
      if (ch === '{' && templateBraceStack.length > 0) {
        templateBraceStack[templateBraceStack.length - 1] += 1;
      } else if (ch === '}' && templateBraceStack.length > 0) {
        templateBraceStack[templateBraceStack.length - 1] -= 1;
        if (templateBraceStack[templateBraceStack.length - 1] === 0) {
          templateBraceStack.pop();
          out.push(' ');
          state = { kind: 'template' };
          i += 1;
          continue;
        }
      }
      out.push(ch);
      i += 1;
      continue;
    }

    if (state.kind === 'line_comment') {
      if (ch === '\n' || ch === '\r') {
        out.push(ch);
        state = { kind: 'code' };
      } else {
        out.push(' ');
      }
      i += 1;
      continue;
    }

    if (state.kind === 'block_comment') {
      if (ch === '*' && next === '/') {
        out.push(' ', ' ');
        state = { kind: 'code' };
        i += 2;
      } else {
        pushNeutral(ch);
        i += 1;
      }
      continue;
    }

    if (state.kind === 'triple_single' || state.kind === 'triple_double') {
      const q = state.kind === 'triple_single' ? "'" : '"';
      if (ch === '\\' && i + 1 < n) {
        pushNeutral(ch);
        pushNeutral(next);
        i += 2;
      } else if (ch === q && next === q && next2 === q) {
        out.push(' ', ' ', ' ');
        state = { kind: 'code' };
        i += 3;
      } else {
        pushNeutral(ch);
        i += 1;
      }
      continue;
    }

    if (state.kind === 'template') {
      if (ch === '\\' && i + 1 < n) {
        pushNeutral(ch);
        pushNeutral(next);
        i += 2;
      } else if (ch === '$' && next === '{') {
        out.push(' ', ' ');
        templateBraceStack.push(1);
        state = { kind: 'code' };
        i += 2;
      } else if (ch === '`') {
        out.push(' ');
        state = { kind: 'code' };
        i += 1;
      } else {
        pushNeutral(ch);
        i += 1;
      }
      continue;
    }

    const quote = state.kind === 'single' ? "'" : '"';
    if (ch === '\\' && i + 1 < n) {
      pushNeutral(ch);
      pushNeutral(next);
      i += 2;
    } else if (ch === quote || ch === '\n' || ch === '\r') {
      out.push(ch === '\n' || ch === '\r' ? ch : ' ');
      state = { kind: 'code' };
      i += 1;
    } else {
      out.push(' ');
      i += 1;
    }
  }

  return out.join('');
}

function escapeRegExp(literal: string): string {
  return literal.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function hasMatchedToken(text: string, tokens: readonly string[]): boolean {
  for (const rawToken of tokens) {
    const token = rawToken.trim();
    if (!token) continue;
    const pattern = new RegExp(escapeRegExp(token), 'i');
    if (pattern.test(text)) return true;
  }
  return false;
}

function clipBoundedMatch(
  file: AgentMaterialMatchedFile,
  entry: AgentMaterialMatchEntry,
): ImpactLocatedMatch | null {
  if (!Number.isInteger(entry.lineNumber) || entry.lineNumber < 1) {
    return null;
  }
  const rawStart = Number.isInteger(entry.startLine) && entry.startLine >= 1 ? entry.startLine : entry.lineNumber;
  const rawEnd = Number.isInteger(entry.endLine) && entry.endLine >= rawStart ? entry.endLine : entry.lineNumber;

  const clampedStart = Math.max(rawStart, entry.lineNumber - IMPACT_MAX_CONTEXT_LINES);
  const clampedEnd = Math.min(rawEnd, entry.lineNumber + IMPACT_MAX_CONTEXT_LINES);
  if (clampedEnd - clampedStart + 1 > IMPACT_MAX_WINDOW_LINES) {
    return null;
  }

  const lines = entry.snippet.split(/\r?\n/);
  const sliceStartIdx = Math.max(0, clampedStart - rawStart);
  const sliceEndIdx = Math.min(lines.length, sliceStartIdx + (clampedEnd - clampedStart + 1));
  const windowLines = lines.slice(sliceStartIdx, sliceEndIdx);
  const boundedSnippet = truncateUtf16Safe(windowLines.join('\n'), IMPACT_MAX_SNIPPET_CHARS);

  return {
    materialRef: file.materialRef,
    displayName: sanitizeMaterialDisplayName(file.displayName),
    lineNumber: entry.lineNumber,
    startLine: clampedStart,
    endLine: Math.max(clampedStart, clampedStart + Math.max(0, windowLines.length - 1)),
    snippet: boundedSnippet,
  };
}

function checkFileLevelAssociation(
  file: Pick<AgentMaterialMatchedFile, 'materialRef' | 'displayName'>,
  scope?: TargetObjectScope,
): AssociationCheckResult {
  const ref = typeof file.materialRef === 'string' ? file.materialRef.trim() : '';
  if (!ref) {
    return {
      associated: false,
      reason: 'invalid_ref',
      detail: '缺少有效的本机文件句柄引用，未确认与目标对象关联。',
    };
  }

  if (scope?.fileAssociationOverrides && Object.prototype.hasOwnProperty.call(scope.fileAssociationOverrides, ref)) {
    if (scope.fileAssociationOverrides[ref] === false) {
      return {
        associated: false,
        reason: 'rejected_ref',
        detail: '文件关联检查未通过，已降级为未定位实现证据。',
      };
    }
  }

  if (scope?.rejectedMaterialRefs?.includes(ref)) {
    return {
      associated: false,
      reason: 'rejected_ref',
      detail: '该文件引用已失效或被标记为非目标对象文件。',
    };
  }

  if (scope?.expectedMaterialRefs && scope.expectedMaterialRefs.length > 0) {
    if (!scope.expectedMaterialRefs.includes(ref)) {
      return {
        associated: false,
        reason: 'same_name_mismatch',
        detail: '当前文件引用与已绑定材料标识不一致，未确认与目标对象关联。',
      };
    }
  }

  const cleanName = sanitizeMaterialDisplayName(file.displayName);
  if (scope?.expectedMaterialRefByName) {
    const exactExpected = scope.expectedMaterialRefByName[cleanName] ?? scope.expectedMaterialRefByName[file.displayName];
    if (exactExpected !== undefined && exactExpected !== ref) {
      return {
        associated: false,
        reason: 'same_name_mismatch',
        detail: '同名文件的句柄标识已变化，疑似替换为同名无关文件，未确认与目标对象关联。',
      };
    }
  }

  if (UNRELATED_OBJECT_FILE_RE.test(cleanName)) {
    return {
      associated: false,
      reason: 'unrelated_object_token',
      detail: '文件名指向非订单超时目标域模块，未确认与目标对象关联。',
    };
  }

  return { associated: true, reason: 'ok', detail: 'ok' };
}

/**
 * Inspects whether a matched file & match entry actually belong to the target
 * order/payment/inventory domain instead of an unrelated object or same-name unrelated file.
 */
export function detectUnrelatedObjectOrSameNameFile(
  file: Pick<AgentMaterialMatchedFile, 'materialRef' | 'displayName'>,
  entry: Pick<AgentMaterialMatchEntry, 'category' | 'lineNumber' | 'startLine' | 'snippet'> &
    Partial<Pick<AgentMaterialMatchEntry, 'endLine' | 'inCommentOrString'>>,
  scope?: TargetObjectScope,
): AssociationCheckResult {
  const fileCheck = checkFileLevelAssociation(file, scope);
  if (!fileCheck.associated) {
    return fileCheck;
  }

  const lines = entry.snippet.split(/\r?\n/);
  const startBase = Number.isInteger(entry.startLine) && entry.startLine >= 1 ? entry.startLine : entry.lineNumber;
  const targetIdx = entry.lineNumber - startBase;
  const targetLine = targetIdx >= 0 && targetIdx < lines.length ? lines[targetIdx]! : entry.snippet;

  const targetLineCode = stripCommentsFromSnippet(targetLine);
  const snippetCode = stripCommentsFromSnippet(entry.snippet);

  if (scope?.excludedObjectTokens && scope.excludedObjectTokens.length > 0) {
    if (
      hasMatchedToken(targetLineCode, scope.excludedObjectTokens) ||
      hasMatchedToken(snippetCode, scope.excludedObjectTokens)
    ) {
      return {
        associated: false,
        reason: 'unrelated_object_token',
        detail: '代码片段命中了排除对象词项，未确认与目标对象关联。',
      };
    }
  }

  if (UNRELATED_OBJECT_CODE_RE.test(targetLineCode) || UNRELATED_OBJECT_CODE_RE.test(snippetCode)) {
    return {
      associated: false,
      reason: 'unrelated_object_token',
      detail: '代码片段操作的是无关业务或基础设施对象，未确认与目标对象关联。',
    };
  }

  if (scope?.requiredObjectTokens && scope.requiredObjectTokens.length > 0) {
    if (!hasMatchedToken(snippetCode, scope.requiredObjectTokens)) {
      return {
        associated: false,
        reason: 'missing_target_object_context',
        detail: '代码片段缺少目标对象上下文词项，未确认与目标对象关联。',
      };
    }
    return { associated: true, reason: 'ok', detail: 'ok' };
  }

  // Default target-object semantic check: require order/trade domain context in non-comment,
  // non-string code for all 3 categories (never trust displayName or generic payment/stock verbs alone).
  if (entry.category === 'timeout_constant') {
    if (!TARGET_ORDER_CONTEXT_RE.test(snippetCode)) {
      return {
        associated: false,
        reason: 'missing_target_object_context',
        detail: '期限常量附近缺少订单/秒杀/关单目标对象语义，未确认与目标对象关联。',
      };
    }
  } else if (entry.category === 'payment_status_query') {
    if (!TARGET_ORDER_CONTEXT_RE.test(snippetCode)) {
      return {
        associated: false,
        reason: 'missing_target_object_context',
        detail: '未确认与订单支付状态查询逻辑关联，已降级为未定位实现证据。',
      };
    }
  } else if (entry.category === 'inventory_release') {
    if (!TARGET_ORDER_CONTEXT_RE.test(snippetCode)) {
      return {
        associated: false,
        reason: 'missing_target_object_context',
        detail: '未确认与关单释放库存目标对象关联，已降级为未定位实现证据。',
      };
    }
  }

  return { associated: true, reason: 'ok', detail: 'ok' };
}

function inferDraftVersion(input: EvaluateImpactAssessmentInput): DraftVersion {
  if (input.draftVersion) return input.draftVersion;
  if (input.evidenceContext) {
    return /^v?3\b/i.test(input.evidenceContext.newDoc.version.trim()) ? 'v3' : 'v4';
  }
  const caseDraft = input.cases?.[0]?.trialContext.draftVersion;
  return caseDraft ?? 'v4';
}

function extractDirectRefsForCategory(
  category: AgentMaterialCategory,
  ctx: ThreeWayEvidenceContext | undefined,
  cases: readonly AcceptanceTestCase[] | undefined,
): DirectEvidenceRef[] {
  const raw: DirectEvidenceRef[] = [];

  if (ctx) {
    const collectRole = (
      clauses: ThreeWayEvidenceContext['oldClauses'],
      kind: 'direct_doc' | 'direct_meeting_paired' | 'direct_meeting_statement',
    ) => {
      for (const clause of clauses) {
        const matchesCat =
          (category === 'timeout_constant' &&
            (clause.action === 'close_order' || clause.action === 'defer_plan') &&
            (clause.metric !== null || clause.subject === 'stock')) ||
          (category === 'payment_status_query' &&
            (clause.action === 'check_payment' ||
              clause.action === 'keep_order' ||
              clause.condition === 'paid' ||
              clause.condition === 'payment_unknown')) ||
          (category === 'inventory_release' && clause.action === 'release_inventory');

        if (!matchesCat) continue;
        const resolvedKind =
          clause.sourceRole === 'meeting' && Array.isArray(clause.pairedWith) && clause.pairedWith.length >= 2
            ? 'direct_meeting_paired'
            : kind;
        for (const r of clause.sourceRefs) {
          const normalized = normalizeDirectEvidenceRef(r, resolvedKind);
          if (
            normalized &&
            isDirectEvidenceRefValid(normalized, ctx.weakClueIds) &&
            isEvidenceRefReachable(normalized, ctx)
          ) {
            raw.push(normalized);
          }
        }
      }
    };

    collectRole(ctx.oldClauses, 'direct_doc');
    collectRole(ctx.meetingClauses, 'direct_meeting_statement');
    collectRole(ctx.newClauses, 'direct_doc');
  }

  if (cases) {
    for (const tc of cases) {
      const relevant =
        (category === 'timeout_constant' &&
          (tc.purposeKey.includes('timeout') ||
            tc.purposeKey.includes('unpaid') ||
            tc.purposeKey.includes('expired') ||
            tc.purposeKey.includes('stock') ||
            tc.expectedOutcome === 'keep_waiting' ||
            tc.expectedOutcome === 'close_order')) ||
        (category === 'payment_status_query' &&
          (tc.purposeKey.includes('payment') ||
            tc.purposeKey.includes('callback') ||
            tc.purposeKey.includes('paid') ||
            tc.expectedOutcome === 'keep_order' ||
            tc.expectedOutcome === 'close_order')) ||
        (category === 'inventory_release' &&
          (tc.expected.includes('库存') ||
            tc.action.includes('库存') ||
            tc.expectedOutcome === 'close_order'));

      if (!relevant) continue;
      for (const r of tc.mergedEvidenceRefs) {
        if (!isDirectEvidenceRefValid(r, ctx?.weakClueIds)) continue;
        if (ctx && !isEvidenceRefReachable(r, ctx)) continue;
        raw.push(r);
      }
    }
  }

  return dedupeDirectEvidenceRefs(raw);
}

function findRelatedCaseIds(
  category: AgentMaterialCategory,
  cases: readonly AcceptanceTestCase[] | undefined,
): string[] {
  if (!cases || cases.length === 0) return [];
  const ids: string[] = [];
  for (const tc of cases) {
    const matches =
      (category === 'timeout_constant' &&
        (tc.category === 'positive' ||
          tc.category === 'boundary' ||
          tc.scopeSubject === 'stock' ||
          tc.purposeKey.includes('unpaid') ||
          tc.purposeKey.includes('expired') ||
          tc.purposeKey.includes('stock'))) ||
      (category === 'payment_status_query' &&
        (tc.category === 'boundary' ||
          tc.category === 'exception' ||
          tc.purposeKey.includes('payment') ||
          tc.purposeKey.includes('callback') ||
          tc.trialContext.paymentState !== 'unpaid_confirmed')) ||
      (category === 'inventory_release' &&
        (tc.category === 'boundary' ||
          tc.expectedOutcome === 'close_order' ||
          tc.title.includes('关单') ||
          tc.action.includes('库存')));

    if (matches && !ids.includes(tc.id)) {
      ids.push(tc.id);
    }
  }
  return ids;
}

function buildRuleBasis(
  category: AgentMaterialCategory,
  draftVersion: DraftVersion,
  ctx: ThreeWayEvidenceContext | undefined,
  cases: readonly AcceptanceTestCase[] | undefined,
): ImpactRuleBasis {
  const meta = CATEGORY_METADATA[category];
  const directRefs = extractDirectRefsForCategory(category, ctx, cases);
  const relatedCaseIds = findRelatedCaseIds(category, cases);
  const missingRuleNotes: string[] = [];

  let summary = '';
  if (category === 'timeout_constant') {
    if (draftVersion === 'v3') {
      summary =
        '当前草稿为 v3：仅笼统写入 15 分钟未付款关闭，未区分秒杀与普通订单适用范围，且缺少存量订单切换规则。';
      missingRuleNotes.push('v3 未限定适用订单对象（missing_scope_subject），不可默认覆盖普通订单 30 分钟规则。');
    } else {
      summary =
        'v4 规则依据：本次秒杀活动订单自下单创建起满 15 分钟、普通订单保持 30 分钟；存量未付订单切换时限仍待补充。';
      missingRuleNotes.push('活动前存量订单（stock）切换时点与沿用策略仍处于待补充状态。');
    }
  } else if (category === 'payment_status_query') {
    if (draftVersion === 'v3') {
      summary =
        '当前草稿为 v3：缺少「关单前先查询支付结果」步骤；须依会议决议补齐先查支付与已付款优先保留依据。';
      missingRuleNotes.push('v3 缺失关单前查支付步骤（missing_payment_check_step）。');
    } else {
      summary =
        'v4 规则依据：到期后须先查询支付结果，确认未付方可关单；已付款订单优先保留，支付态未知禁止直接关闭（待补重试规则）。';
      missingRuleNotes.push('支付结果未知（payment_unknown）的重试次数、间隔与最长等待时间仍待补充。');
    }
  } else {
    summary =
      '规则依据：须在确认未付且完成关单动作之后再执行库存释放；现有文档与会议纪要未写明异步延迟与失败回滚细节（immediacy 保持未指定）。';
    if (draftVersion === 'v3') {
      missingRuleNotes.push('v3 未前置查支付步骤且未限定订单范围，存在误关单连带误释库存风险。');
    }
  }

  return {
    category,
    categoryLabel: meta.label,
    summary,
    draftVersion,
    directRefs,
    missingRuleNotes,
    relatedCaseIds,
  };
}

function buildNoCodeObservedEvidence(
  status: Exclude<ImpactMaterialStatus, 'authorized'>,
): ImpactObservedEvidence {
  switch (status) {
    case 'unavailable':
      return {
        status: 'no_code_mode',
        isValidCodeEvidence: false,
        statusLabel: '无代码业务检查模式',
        reason: 'unavailable',
        detail:
          '当前环境未启用本机只读文件代理，已自动展示完整无代码业务检查清单（不读取目录，也不索取项目本地路径）。',
      };
    case 'denied':
      return {
        status: 'no_code_mode',
        isValidCodeEvidence: false,
        statusLabel: '无代码业务检查模式',
        reason: 'no_permission',
        detail:
          '未授予本机代码读取权限或已取消选择，已展示完整无代码业务检查清单（不读取目录，也不索取项目本地路径）。',
      };
    case 'revoked':
      return {
        status: 'no_code_mode',
        isValidCodeEvidence: false,
        statusLabel: '无代码业务检查模式',
        reason: 'revoked',
        detail:
          '文件读取授权已撤销，全部代码片段与行号已清零；当前仅展示无代码业务检查清单。',
      };
    case 'stale':
      return {
        status: 'no_code_mode',
        isValidCodeEvidence: false,
        statusLabel: '无代码业务检查模式',
        reason: 'stale',
        detail:
          '授权材料或评审版本已变更/失效，旧代码片段与行号已自动清零；可核对无代码业务检查清单或手动重建。',
      };
    default:
      return {
        status: 'no_code_mode',
        isValidCodeEvidence: false,
        statusLabel: '无代码业务检查模式',
        reason: 'unrequested',
        detail:
          '尚未授权本机参考代码文件，当前已完整展示业务规则依据与待核查清单（无需提供任何本地目录路径）。',
      };
  }
}

function evaluateCategoryObservedEvidence(
  category: AgentMaterialCategory,
  materialStatus: ImpactMaterialStatus,
  matchedFiles: readonly AgentMaterialMatchedFile[],
  scope?: TargetObjectScope,
): ImpactObservedEvidence {
  if (materialStatus !== 'authorized') {
    return buildNoCodeObservedEvidence(materialStatus);
  }

  const locatedMatches: ImpactLocatedMatch[] = [];
  const weakHintFileRefs = new Set<string>();
  let ignoredWeakHintCount = 0;
  let rejectedUnrelatedCount = 0;

  for (const file of matchedFiles) {
    const fileAssociation = checkFileLevelAssociation(file, scope);
    if (!fileAssociation.associated) {
      const catMatchCount = file.matches.filter((entry) => entry.category === category).length;
      rejectedUnrelatedCount += Math.max(1, catMatchCount);
      continue;
    }

    let perFileLocatedCount = 0;

    for (const entry of file.matches) {
      if (entry.category !== category) continue;

      if (entry.inCommentOrString) {
        ignoredWeakHintCount += 1;
        weakHintFileRefs.add(file.materialRef);
        continue;
      }

      const semanticAssociation = detectUnrelatedObjectOrSameNameFile(file, entry, scope);
      if (!semanticAssociation.associated) {
        rejectedUnrelatedCount += 1;
        continue;
      }

      if (perFileLocatedCount >= IMPACT_MAX_MATCHES_PER_FILE) {
        continue;
      }

      const clipped = clipBoundedMatch(file, entry);
      if (!clipped) {
        rejectedUnrelatedCount += 1;
        continue;
      }

      locatedMatches.push(clipped);
      perFileLocatedCount += 1;
    }
  }

  if (locatedMatches.length > 0) {
    return {
      status: 'located',
      isValidCodeEvidence: true,
      statusLabel: '已定位代码片段（非调用证明）',
      matches: locatedMatches,
      ignoredWeakHintCount,
      rejectedUnrelatedCount,
    };
  }

  if (ignoredWeakHintCount > 0) {
    return {
      status: 'weak_hint',
      isValidCodeEvidence: false,
      statusLabel: '弱提示（注释/字符串出现词项）',
      detail:
        '仅在注释或字符串字面量中出现相关词项，不作为有效代码实现证据，亦不保留旧行号或代码片段。',
      hintFileCount: weakHintFileRefs.size,
    };
  }

  if (rejectedUnrelatedCount > 0) {
    return {
      status: 'unlocated',
      isValidCodeEvidence: false,
      statusLabel: '未确认与目标对象关联',
      reasonCode: 'unrelated_object_or_file',
      detail:
        '命中片段来自无关业务对象或疑似同名无关文件，未确认与目标对象关联，已降级为未定位实现证据并清除旧行号。',
      rejectedCandidateCount: rejectedUnrelatedCount,
    };
  }

  return {
    status: 'unlocated',
    isValidCodeEvidence: false,
    statusLabel: '未定位实现证据',
    reasonCode: 'no_matching_line',
    detail: '已授权的代码文件中未命中该检查项，请按右侧业务与生产核查清单人工确认实际实现位置。',
    rejectedCandidateCount: 0,
  };
}

function summarizeItems(
  items: readonly ImpactCategoryAssessment[],
  authorizedFileCount: number,
): ImpactAssessmentSummary {
  let locatedCount = 0;
  let weakHintCount = 0;
  let unlocatedCount = 0;
  let noCodeCount = 0;

  for (const item of items) {
    switch (item.observedEvidence.status) {
      case 'located':
        locatedCount += 1;
        break;
      case 'weak_hint':
        weakHintCount += 1;
        break;
      case 'unlocated':
        unlocatedCount += 1;
        break;
      case 'no_code_mode':
        noCodeCount += 1;
        break;
    }
  }

  return {
    totalCategories: items.length,
    locatedCount,
    weakHintCount,
    unlocatedCount,
    noCodeCount,
    authorizedFileCount,
  };
}

/**
 * Evaluates three-column R&D impact assessment across closed categories (`timeout_constant`,
 * `payment_status_query`, `inventory_release`). Never retains prior code lines when unauthorized,
 * weak-hinted, moved to an unrelated object, or replaced with a same-name unrelated file.
 */
export function evaluateImpactAssessment(
  input: EvaluateImpactAssessmentInput,
): ImpactAssessmentResult {
  const draftVersion = inferDraftVersion(input);
  const requestedCategories =
    input.categories && input.categories.length > 0
      ? IMPACT_CATEGORIES.filter((cat) => input.categories!.includes(cat))
      : [...IMPACT_CATEGORIES];
  const activeCategories = requestedCategories.length > 0 ? requestedCategories : [...IMPACT_CATEGORIES];

  // Strictly ignore any matchedFiles whenever materialStatus is not 'authorized'.
  const authorizedFiles =
    input.materialStatus === 'authorized' ? (input.matchedFiles ?? []) : [];

  const authorizedDisplayNames =
    input.materialStatus === 'authorized'
      ? Array.from(new Set(authorizedFiles.map((f) => sanitizeMaterialDisplayName(f.displayName))))
      : [];

  const items: ImpactCategoryAssessment[] = activeCategories.map((category) => {
    const ruleBasis = buildRuleBasis(category, draftVersion, input.evidenceContext, input.cases);
    const observedEvidence = evaluateCategoryObservedEvidence(
      category,
      input.materialStatus,
      authorizedFiles,
      input.targetObjectScope,
    );
    const toVerify = CATEGORY_METADATA[category].verificationChecklist;
    return {
      category,
      ruleBasis,
      observedEvidence,
      toVerify,
    };
  });

  const summary = summarizeItems(items, authorizedDisplayNames.length);

  return {
    disclaimer: IMPACT_NON_PROOF_DISCLAIMER,
    draftVersion,
    ...(input.snapshotKey !== undefined ? { snapshotKey: input.snapshotKey } : {}),
    materialStatus: input.materialStatus,
    hasCodeEvidence: summary.locatedCount > 0,
    authorizedDisplayNames,
    items,
    summary,
  };
}

/**
 * Immediately zeroes all code snippets, line numbers (`lineNumber`, `startLine`, `endLine`),
 * and authorized file `displayName`s while preserving pure no-code `ruleBasis` and `toVerify`.
 */
export function clearCodeEvidenceFromAssessment(
  assessment: ImpactAssessmentResult,
  reason: ImpactClearReason,
  targetStatus?: Exclude<ImpactMaterialStatus, 'authorized'>,
): ImpactAssessmentResult {
  const nextStatus: Exclude<ImpactMaterialStatus, 'authorized'> =
    targetStatus ??
    (reason === 'revoked'
      ? 'revoked'
      : reason === 'stale'
        ? 'stale'
        : assessment.materialStatus === 'unavailable'
          ? 'unavailable'
          : 'denied');

  const noCodeEvidence = buildNoCodeObservedEvidence(nextStatus);

  const clearedItems: ImpactCategoryAssessment[] = assessment.items.map((item) => ({
    category: item.category,
    ruleBasis: item.ruleBasis,
    observedEvidence: noCodeEvidence,
    toVerify: item.toVerify,
  }));

  const summary = summarizeItems(clearedItems, 0);

  return {
    disclaimer: IMPACT_NON_PROOF_DISCLAIMER,
    draftVersion: assessment.draftVersion,
    ...(assessment.snapshotKey !== undefined ? { snapshotKey: assessment.snapshotKey } : {}),
    materialStatus: nextStatus,
    hasCodeEvidence: false,
    authorizedDisplayNames: [],
    items: clearedItems,
    summary,
  };
}
