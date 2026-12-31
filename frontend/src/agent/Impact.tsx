/**
 * Wave 31 Batch III R&D impact dual-layer presentation view (`M31-FE-003`).
 *
 * Strictly enforces `CCR-039 DESKTOP_MATERIAL_AND_CHECKS.md §3` & `W31-06-01..04`:
 * - Parallel 3-column layout per closed category (`timeout_constant`, `payment_status_query`,
 *   `inventory_release`): 规则依据 / 看到了什么 / 还要验证什么.
 * - Always displays fixed disclaimer: `代码行存在不证明已在生产被调用`.
 * - Never accesses Node/FS/Electron directly, never asks for a local project directory path,
 *   never stores persistent state, and never emits production call-chain / launched claims.
 * - Downgrades comment/string hits to `弱提示（注释/字符串出现词项）` and unrelated objects /
 *   same-name unrelated files to `未确认与目标对象关联` / `未定位实现证据`.
 * - Immediately zeroes code snippets, line numbers, and file names on revoke or `stale`.
 */

import { useEffect, useMemo, useState } from 'react';
import type { AgentMaterialCategory } from '../types/bridge';
import {
  clearCodeEvidenceFromAssessment,
  getImpactCategoryMeta,
  IMPACT_CATEGORIES,
  type ImpactAssessmentResult,
  type ImpactCategoryAssessment,
  type ImpactClearReason,
  type ImpactMaterialStatus,
  type ImpactObservedEvidence,
} from '../review/agent/impact';

export interface ImpactProps {
  assessment: ImpactAssessmentResult;
  materialStatus?: ImpactMaterialStatus;
  selectedCategory?: AgentMaterialCategory;
  onSelectCategory?: (category: AgentMaterialCategory) => void;
  darkMode?: boolean;
  onRevokeAuthorization?: () => void;
  onRebuildNoCodeChecklist?: () => void;
  onJumpToRelatedCase?: (caseId: string) => void;
  onRequestMaterialPick?: () => void;
}

const ROLE_LABELS = {
  old_doc: '旧稿',
  meeting: '主会',
  new_doc: '新稿',
} as const;

const MATERIAL_STATUS_BADGE: Record<
  ImpactMaterialStatus,
  { text: string; lightCls: string; darkCls: string }
> = {
  authorized: {
    text: '已授权本机代码（只读片段）',
    lightCls: 'border-sky-300 bg-sky-50 text-sky-900',
    darkCls: 'border-sky-700 bg-sky-950/60 text-sky-200',
  },
  unavailable: {
    text: '无文件桥 · 纯业务检查模式',
    lightCls: 'border-slate-300 bg-slate-100 text-slate-800',
    darkCls: 'border-slate-600 bg-slate-800 text-slate-200',
  },
  unrequested: {
    text: '未选文件 · 纯业务检查模式',
    lightCls: 'border-slate-300 bg-slate-100 text-slate-800',
    darkCls: 'border-slate-600 bg-slate-800 text-slate-200',
  },
  denied: {
    text: '未授权读取 · 纯业务检查模式',
    lightCls: 'border-amber-300 bg-amber-50 text-amber-900',
    darkCls: 'border-amber-700 bg-amber-950/60 text-amber-200',
  },
  revoked: {
    text: '已撤销授权 · 代码片段已清零',
    lightCls: 'border-amber-300 bg-amber-50 text-amber-900',
    darkCls: 'border-amber-700 bg-amber-950/60 text-amber-200',
  },
  stale: {
    text: '授权已失效（stale）· 代码片段已清零',
    lightCls: 'border-rose-300 bg-rose-50 text-rose-900',
    darkCls: 'border-rose-700 bg-rose-950/60 text-rose-200',
  },
};

function statusToClearReason(status: Exclude<ImpactMaterialStatus, 'authorized'>): ImpactClearReason {
  if (status === 'revoked') return 'revoked';
  if (status === 'stale') return 'stale';
  return 'no_permission';
}

function observedBadgeInfo(
  evidence: ImpactObservedEvidence,
  darkMode: boolean,
): { symbol: string; text: string; className: string } {
  switch (evidence.status) {
    case 'located':
      return {
        symbol: '•',
        text: evidence.statusLabel,
        className: darkMode
          ? 'border-sky-700 bg-sky-950/70 text-sky-200'
          : 'border-sky-300 bg-sky-50 text-sky-900 dark:border-sky-700 dark:bg-sky-950/70 dark:text-sky-200',
      };
    case 'weak_hint':
      return {
        symbol: '!',
        text: evidence.statusLabel,
        className: darkMode
          ? 'border-amber-700 bg-amber-950/70 text-amber-200'
          : 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950/70 dark:text-amber-200',
      };
    case 'unlocated':
      return {
        symbol: '?',
        text: evidence.statusLabel,
        className: darkMode
          ? 'border-rose-700 bg-rose-950/70 text-rose-200'
          : 'border-rose-300 bg-rose-50 text-rose-900 dark:border-rose-700 dark:bg-rose-950/70 dark:text-rose-200',
      };
    default:
      return {
        symbol: '–',
        text: evidence.statusLabel,
        className: darkMode
          ? 'border-slate-600 bg-slate-800 text-slate-200'
          : 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200',
      };
  }
}

function compactTabStatusLabel(evidence: ImpactObservedEvidence): string {
  switch (evidence.status) {
    case 'located':
      return `已定位 ${evidence.matches.length} 处`;
    case 'weak_hint':
      return '弱提示';
    case 'unlocated':
      return evidence.statusLabel === '未确认与目标对象关联' ? '未关联目标' : '未定位';
    default:
      return '无代码清单';
  }
}

export function Impact({
  assessment,
  materialStatus,
  selectedCategory,
  onSelectCategory,
  darkMode = false,
  onRevokeAuthorization,
  onRebuildNoCodeChecklist,
  onJumpToRelatedCase,
  onRequestMaterialPick,
}: ImpactProps) {
  const [internalCategory, setInternalCategory] = useState<AgentMaterialCategory>(
    () => assessment.items[0]?.category ?? IMPACT_CATEGORIES[0],
  );
  const [locallyRevokedForAssessment, setLocallyRevokedForAssessment] =
    useState<ImpactAssessmentResult | null>(null);

  useEffect(() => {
    setLocallyRevokedForAssessment(null);
  }, [assessment]);

  const rawMaterialStatus = materialStatus ?? assessment.materialStatus;
  const isLocallyRevoked = locallyRevokedForAssessment === assessment;
  const effectiveMaterialStatus: ImpactMaterialStatus =
    isLocallyRevoked && rawMaterialStatus === 'authorized' ? 'revoked' : rawMaterialStatus;

  const displayAssessment = useMemo<ImpactAssessmentResult>(() => {
    if (effectiveMaterialStatus !== 'authorized') {
      if (
        assessment.materialStatus === effectiveMaterialStatus &&
        !assessment.hasCodeEvidence &&
        assessment.authorizedDisplayNames.length === 0 &&
        assessment.items.every((item) => item.observedEvidence.status === 'no_code_mode')
      ) {
        return assessment;
      }
      return clearCodeEvidenceFromAssessment(
        assessment,
        statusToClearReason(effectiveMaterialStatus),
        effectiveMaterialStatus,
      );
    }
    return assessment;
  }, [assessment, effectiveMaterialStatus]);

  const activeCategory: AgentMaterialCategory =
    selectedCategory ?? internalCategory;

  const activeItem: ImpactCategoryAssessment | undefined =
    displayAssessment.items.find((item) => item.category === activeCategory) ??
    displayAssessment.items[0];

  const handleSelectCategory = (category: AgentMaterialCategory) => {
    if (selectedCategory === undefined) {
      setInternalCategory(category);
    }
    onSelectCategory?.(category);
  };

  const handleRevoke = () => {
    setLocallyRevokedForAssessment(assessment);
    onRevokeAuthorization?.();
  };

  const handleRebuild = () => {
    onRebuildNoCodeChecklist?.();
  };

  const rootCls = darkMode
    ? 'border-slate-700 bg-slate-950 text-slate-100'
    : 'border-slate-200 bg-white text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100';

  const cardCls = darkMode
    ? 'border-slate-700 bg-slate-900 text-slate-100'
    : 'border-slate-200 bg-slate-50/70 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100';

  const subCardCls = darkMode
    ? 'border-slate-700 bg-slate-950 text-slate-200'
    : 'border-slate-200 bg-white text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200';

  const mutedCls = darkMode
    ? 'text-slate-400'
    : 'text-slate-600 dark:text-slate-400';

  const statusBadgeMeta = MATERIAL_STATUS_BADGE[effectiveMaterialStatus];
  const statusBadgeCls = darkMode ? statusBadgeMeta.darkCls : statusBadgeMeta.lightCls;

  const activeObservedBadge = activeItem
    ? observedBadgeInfo(activeItem.observedEvidence, darkMode)
    : null;

  return (
    <section
      aria-label="研发影响与无代码业务检查"
      data-testid="w31-impact-panel"
      data-dark-mode={darkMode ? 'true' : 'false'}
      data-material-status={effectiveMaterialStatus}
      data-draft-version={displayAssessment.draftVersion}
      className={`space-y-4 rounded-lg border p-4 text-sm ${rootCls}`}
    >
      {/* Header & authorization controls */}
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200/80 pb-3 dark:border-slate-800">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold">研发影响分析（三列对照）</h2>
            <span
              data-testid="w31-impact-draft-badge"
              className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${
                darkMode
                  ? 'border-slate-600 bg-slate-800 text-slate-200'
                  : 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200'
              }`}
            >
              基于 {displayAssessment.draftVersion} 草稿
            </span>
            <span
              data-testid="w31-impact-material-status-badge"
              className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${statusBadgeCls}`}
            >
              {statusBadgeMeta.text}
            </span>
          </div>
          <p className={`text-xs ${mutedCls}`}>
            仅按三类检查项对照业务依据、受控只读片段与线上核查要点；未授权时完整提供无代码业务检查清单。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {effectiveMaterialStatus === 'authorized' ? (
            <button
              type="button"
              data-testid="w31-impact-revoke-btn"
              onClick={handleRevoke}
              className={`rounded-md border px-3 py-1.5 text-xs font-medium transition ${
                darkMode
                  ? 'border-rose-600 bg-rose-950/60 text-rose-200 hover:bg-rose-900/70'
                  : 'border-rose-300 bg-rose-50 text-rose-900 hover:bg-rose-100 dark:border-rose-600 dark:bg-rose-950/60 dark:text-rose-200'
              }`}
            >
              撤销文件授权
            </button>
          ) : (
            <>
              {onRebuildNoCodeChecklist ? (
                <button
                  type="button"
                  data-testid="w31-impact-rebuild-btn"
                  onClick={handleRebuild}
                  className={`rounded-md border px-3 py-1.5 text-xs font-medium transition ${
                    darkMode
                      ? 'border-slate-600 bg-slate-800 text-slate-200 hover:bg-slate-700'
                      : 'border-slate-300 bg-white text-slate-800 hover:bg-slate-50 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200'
                  }`}
                >
                  重建无代码业务检查
                </button>
              ) : null}
              {onRequestMaterialPick && effectiveMaterialStatus !== 'unavailable' ? (
                <button
                  type="button"
                  data-testid="w31-impact-pick-btn"
                  onClick={onRequestMaterialPick}
                  className="rounded-md border border-sky-600 bg-sky-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-sky-700"
                >
                  选择本机参考代码（只读）
                </button>
              ) : null}
            </>
          )}
        </div>
      </header>

      {/* Fixed mandatory non-proof disclaimer */}
      <div
        role="note"
        data-testid="w31-impact-disclaimer"
        className={`rounded-md border px-3 py-2 text-xs font-semibold ${
          darkMode
            ? 'border-amber-700 bg-amber-950/50 text-amber-200'
            : 'border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-700 dark:bg-amber-950/50 dark:text-amber-200'
        }`}
      >
        重要边界：{displayAssessment.disclaimer}
      </div>

      {/* Authorized file names bar (cleared immediately on revoke / stale / no-code mode) */}
      {effectiveMaterialStatus === 'authorized' &&
      displayAssessment.authorizedDisplayNames.length > 0 ? (
        <div
          data-testid="w31-impact-authorized-files"
          className={`flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-xs ${cardCls}`}
        >
          <span className="font-medium">当前只读已授权文件：</span>
          {displayAssessment.authorizedDisplayNames.map((name) => (
            <code
              key={name}
              className={`rounded border px-1.5 py-0.5 text-[11px] ${subCardCls}`}
            >
              {name}
            </code>
          ))}
        </div>
      ) : null}

      {/* Interactive 3-category switcher */}
      <div
        role="tablist"
        aria-label="研发影响三类检查项"
        className="grid grid-cols-1 gap-2 sm:grid-cols-3"
      >
        {displayAssessment.items.map((item) => {
          const isSelected = activeItem?.category === item.category;
          const meta = getImpactCategoryMeta(item.category);
          const tabStatusText = compactTabStatusLabel(item.observedEvidence);

          return (
            <button
              key={item.category}
              type="button"
              role="tab"
              aria-selected={isSelected}
              data-testid={`w31-impact-tab-${item.category}`}
              data-active={isSelected ? 'true' : 'false'}
              onClick={() => handleSelectCategory(item.category)}
              className={`flex flex-col items-start gap-1 rounded-md border px-3 py-2.5 text-left transition ${
                isSelected
                  ? darkMode
                    ? 'border-sky-500 bg-sky-950/60 text-sky-100 ring-1 ring-sky-500'
                    : 'border-sky-600 bg-sky-50/70 text-sky-950 ring-1 ring-sky-600 dark:border-sky-500 dark:bg-sky-950/60 dark:text-sky-100'
                  : darkMode
                    ? 'border-slate-700 bg-slate-900 text-slate-200 hover:bg-slate-800'
                    : 'border-slate-200 bg-slate-50 text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200'
              }`}
            >
              <div className="flex w-full items-center justify-between gap-2">
                <span className="text-xs font-semibold">{meta.label}</span>
                <span
                  className={`rounded border px-1.5 py-0.5 text-[11px] ${
                    darkMode
                      ? 'border-slate-600 bg-slate-800 text-slate-200'
                      : 'border-slate-300 bg-white text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200'
                  }`}
                >
                  {tabStatusText}
                </span>
              </div>
              <span className={`text-[11px] leading-snug ${mutedCls}`}>
                {meta.shortBusinessCue}
              </span>
            </button>
          );
        })}
      </div>

      {/* Parallel 3-column detail view for active category */}
      {activeItem ? (
        <div
          role="tabpanel"
          aria-label={`${activeItem.ruleBasis.categoryLabel} 三列对照`}
          data-testid="w31-impact-columns"
          data-category={activeItem.category}
          className="grid grid-cols-1 gap-3 md:grid-cols-3"
        >
          {/* Column 1: 规则依据 */}
          <div
            data-testid="w31-impact-col-rule-basis"
            className={`space-y-3 rounded-md border p-3 ${cardCls}`}
          >
            <div className="flex items-center justify-between gap-2 border-b border-slate-200/70 pb-2 dark:border-slate-700">
              <h3 className="text-xs font-semibold uppercase tracking-wide">规则依据</h3>
              <span className={`text-[11px] ${mutedCls}`}>
                {activeItem.ruleBasis.categoryLabel}
              </span>
            </div>

            <p className="text-xs leading-relaxed">{activeItem.ruleBasis.summary}</p>

            {activeItem.ruleBasis.missingRuleNotes.length > 0 ? (
              <ul className="space-y-1 text-[11px] text-amber-800 dark:text-amber-200">
                {activeItem.ruleBasis.missingRuleNotes.map((note, idx) => (
                  <li
                    key={`missing-note-${idx}`}
                    className={`rounded border px-2 py-1 ${
                      darkMode
                        ? 'border-amber-800 bg-amber-950/40'
                        : 'border-amber-200 bg-amber-50/70 dark:border-amber-800 dark:bg-amber-950/40'
                    }`}
                  >
                    待补说明：{note}
                  </li>
                ))}
              </ul>
            ) : null}

            {activeItem.ruleBasis.directRefs.length > 0 ? (
              <div className="space-y-1.5">
                <p className={`text-[11px] font-medium ${mutedCls}`}>直接出处</p>
                {activeItem.ruleBasis.directRefs.map((ref) => (
                  <div
                    key={`${ref.role}-${ref.docId ?? ''}-${ref.id}-${ref.row ?? ''}-${ref.quote}`}
                    className={`rounded border px-2 py-1.5 text-[11px] ${subCardCls}`}
                  >
                    <div className="mb-0.5 flex flex-wrap items-center gap-1.5 font-medium">
                      <span className="rounded bg-slate-200/80 px-1 py-0.5 text-[10px] text-slate-800 dark:bg-slate-800 dark:text-slate-200">
                        {ROLE_LABELS[ref.role]}
                      </span>
                      <span>
                        {ref.headingPath ?? ref.timeLabel ?? ref.id}
                      </span>
                    </div>
                    <p className={mutedCls}>{ref.quote}</p>
                  </div>
                ))}
              </div>
            ) : null}

            {onJumpToRelatedCase && activeItem.ruleBasis.relatedCaseIds.length > 0 ? (
              <div className="space-y-1.5 pt-1">
                <p className={`text-[11px] font-medium ${mutedCls}`}>关联验收用例</p>
                <div className="flex flex-wrap gap-1.5">
                  {activeItem.ruleBasis.relatedCaseIds.map((caseId) => (
                    <button
                      key={caseId}
                      type="button"
                      data-testid={`w31-impact-jump-case-${caseId}`}
                      onClick={() => onJumpToRelatedCase(caseId)}
                      className={`rounded border px-2 py-1 text-[11px] font-medium transition ${
                        darkMode
                          ? 'border-sky-700 bg-sky-950/60 text-sky-200 hover:bg-sky-900/70'
                          : 'border-sky-300 bg-white text-sky-800 hover:bg-sky-50 dark:border-sky-700 dark:bg-sky-950/60 dark:text-sky-200'
                      }`}
                    >
                      回跳对应验收用例（{caseId}）
                    </button>
                  ))}
                </div>
              </div>
            ) : null}
          </div>

          {/* Column 2: 看到了什么 */}
          <div
            data-testid="w31-impact-col-observed"
            className={`space-y-3 rounded-md border p-3 ${cardCls}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 pb-2 dark:border-slate-700">
              <h3 className="text-xs font-semibold uppercase tracking-wide">看到了什么</h3>
              {activeObservedBadge ? (
                <span
                  data-testid="w31-impact-observed-badge"
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-medium ${activeObservedBadge.className}`}
                >
                  <span aria-hidden="true">{activeObservedBadge.symbol}</span>
                  <span>{activeObservedBadge.text}</span>
                </span>
              ) : null}
            </div>

            {activeItem.observedEvidence.status === 'located' ? (
              <div className="space-y-2.5">
                {activeItem.observedEvidence.matches.map((match, idx) => (
                  <div
                    key={`${match.materialRef}-${match.lineNumber}-${idx}`}
                    data-testid={`w31-impact-located-match-${idx}`}
                    className={`space-y-1.5 rounded border p-2.5 ${subCardCls}`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5 text-xs">
                      <code
                        data-testid={`w31-impact-match-filename-${idx}`}
                        className="font-semibold"
                      >
                        {match.displayName}
                      </code>
                      <span
                        data-testid={`w31-impact-match-line-${idx}`}
                        className="rounded border border-sky-300 bg-sky-50 px-1.5 py-0.5 text-[11px] font-medium text-sky-900 dark:border-sky-700 dark:bg-sky-950/70 dark:text-sky-200"
                      >
                        第 {match.lineNumber} 行（窗口 {match.startLine}–{match.endLine} 行）
                      </span>
                    </div>
                    <pre
                      data-testid={`w31-impact-match-snippet-${idx}`}
                      className={`overflow-x-auto rounded border p-2 font-mono text-[11px] leading-relaxed whitespace-pre-wrap break-words ${
                        darkMode
                          ? 'border-slate-800 bg-slate-900 text-slate-100'
                          : 'border-slate-200 bg-slate-50 text-slate-900 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100'
                      }`}
                    >
                      <code>{match.snippet}</code>
                    </pre>
                  </div>
                ))}

                {activeItem.observedEvidence.ignoredWeakHintCount > 0 ||
                activeItem.observedEvidence.rejectedUnrelatedCount > 0 ? (
                  <p className={`text-[11px] ${mutedCls}`}>
                    已过滤非有效证据命中：注释/字符串 {activeItem.observedEvidence.ignoredWeakHintCount} 处，
                    未关联目标对象 {activeItem.observedEvidence.rejectedUnrelatedCount} 处。
                  </p>
                ) : null}
              </div>
            ) : activeItem.observedEvidence.status === 'weak_hint' ? (
              <div
                role="status"
                data-testid="w31-impact-weak-hint"
                className={`space-y-1.5 rounded border p-3 text-xs ${
                  darkMode
                    ? 'border-amber-700 bg-amber-950/50 text-amber-200'
                    : 'border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-700 dark:bg-amber-950/50 dark:text-amber-200'
                }`}
              >
                <p className="font-semibold">{activeItem.observedEvidence.statusLabel}</p>
                <p className="leading-relaxed">{activeItem.observedEvidence.detail}</p>
              </div>
            ) : activeItem.observedEvidence.status === 'unlocated' ? (
              <div
                role="status"
                data-testid="w31-impact-unlocated"
                className={`space-y-1.5 rounded border p-3 text-xs ${
                  darkMode
                    ? 'border-rose-700 bg-rose-950/50 text-rose-200'
                    : 'border-rose-300 bg-rose-50 text-rose-950 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-200'
                }`}
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-semibold">{activeItem.observedEvidence.statusLabel}</span>
                  {activeItem.observedEvidence.statusLabel !== '未定位实现证据' ? (
                    <span className="rounded border border-rose-400/70 px-1.5 py-0.5 text-[10px]">
                      未定位实现证据
                    </span>
                  ) : null}
                </div>
                <p className="leading-relaxed">{activeItem.observedEvidence.detail}</p>
              </div>
            ) : (
              <div
                role="status"
                data-testid="w31-impact-no-code"
                className={`space-y-1.5 rounded border p-3 text-xs ${subCardCls}`}
              >
                <p className="font-semibold">{activeItem.observedEvidence.statusLabel}</p>
                <p className={`leading-relaxed ${mutedCls}`}>
                  {activeItem.observedEvidence.detail}
                </p>
              </div>
            )}
          </div>

          {/* Column 3: 还要验证什么 */}
          <div
            data-testid="w31-impact-col-to-verify"
            className={`space-y-3 rounded-md border p-3 ${cardCls}`}
          >
            <div className="flex items-center justify-between gap-2 border-b border-slate-200/70 pb-2 dark:border-slate-700">
              <h3 className="text-xs font-semibold uppercase tracking-wide">还要验证什么</h3>
              <span className={`text-[11px] ${mutedCls}`}>上线前核查清单</span>
            </div>

            <ul className="space-y-2">
              {activeItem.toVerify.map((verifyItem) => (
                <li
                  key={verifyItem.id}
                  data-testid={`w31-impact-verify-${verifyItem.id}`}
                  className={`space-y-1 rounded border p-2.5 ${subCardCls}`}
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
                        darkMode
                          ? 'border-emerald-700 bg-emerald-950/60 text-emerald-200'
                          : 'border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-200'
                      }`}
                    >
                      {verifyItem.dimension}
                    </span>
                    <span className="text-xs font-semibold">{verifyItem.title}</span>
                  </div>
                  <p className={`text-[11px] leading-relaxed ${mutedCls}`}>
                    {verifyItem.detail}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}
    </section>
  );
}

export default Impact;
