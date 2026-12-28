/**
 * Pre-meeting topic selection & handoff panel (M28-FE-002).
 *
 * Guarantees (LIVE.md §1):
 * - Manual typed topics work with zero history fetch or graph calls.
 * - Editing a history candidate immediately detaches history binding (`sourceKind: 'typed'`).
 * - Re-verifies history snapshot before calling `watchStore.armTopics`;
 *   if stale, clears history candidates while preserving manual drafts.
 * - `includeSelf` always defaults to `false`. 0-topic start is always allowed.
 */

import { useState } from 'react';
import { Button } from '../components/ui';
import {
  MAX_WATCH_TOPICS,
  validateTopicQuestion,
  type SafePrepareCandidate,
} from './briefAdapter';
import {
  PrepareSourceError,
  recheckPrepareSource,
  type LoadedPrepareSource,
  type PrepareScopeReader,
} from './prepareSources';
import { useWatchStore, type WatchTopicSourceKind } from './watchStore';

interface EditableCandidate {
  id: string;
  question: string;
  checked: boolean;
  sourceKind: WatchTopicSourceKind;
  originalQuestion: string;
}

export interface PreparePanelProps {
  api?: PrepareScopeReader;
  loadedSource?: LoadedPrepareSource | null;
  candidates?: readonly SafePrepareCandidate[];
  skippedCount?: number;
  onArmed?: () => void;
  onClose?: () => void;
}

export function PreparePanel({
  api,
  loadedSource = null,
  candidates = [],
  skippedCount = 0,
  onArmed,
  onClose,
}: PreparePanelProps) {
  const armTopics = useWatchStore((s) => s.armTopics);
  const [items, setItems] = useState<EditableCandidate[]>(() =>
    candidates.map((c) => ({
      id: `cand_${c.slot}`,
      question: c.question,
      checked: true,
      sourceKind: 'prepared',
      originalQuestion: c.question,
    })),
  );
  const [typedDraft, setTypedDraft] = useState('');
  const [includeSelf, setIncludeSelf] = useState(false);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const selectedCount = items.filter((item) => item.checked).length;

  function handleToggle(id: string) {
    setItems((prev) =>
      prev.map((item) => (item.id === id ? { ...item, checked: !item.checked } : item)),
    );
    setError('');
  }

  function handleEdit(id: string, value: string) {
    setItems((prev) =>
      prev.map((item) => {
        if (item.id !== id) return item;
        const detached = item.sourceKind === 'prepared' && value !== item.originalQuestion;
        return {
          ...item,
          question: value,
          sourceKind: detached ? 'typed' : item.sourceKind,
        };
      }),
    );
    setError('');
  }

  function handleAddTyped() {
    const check = validateTopicQuestion(typedDraft);
    if (!check.ok) {
      setError(check.message);
      return;
    }
    if (items.some((i) => i.question.trim() === check.value)) {
      setError('已存在相同问题，未重复添加');
      return;
    }
    if (items.length >= MAX_WATCH_TOPICS) {
      setError(`最多关注 ${MAX_WATCH_TOPICS} 项，第 ${MAX_WATCH_TOPICS + 1} 项不可加入`);
      return;
    }
    setItems((prev) => [
      ...prev,
      {
        id: `typed_${Date.now()}_${prev.length}`,
        question: check.value,
        checked: true,
        sourceKind: 'typed',
        originalQuestion: check.value,
      },
    ]);
    setTypedDraft('');
    setError('');
  }

  async function handleConfirmArm() {
    if (submitting) return;
    setError('');
    const chosen = items.filter((item) => item.checked);
    const hasPrepared = chosen.some((item) => item.sourceKind === 'prepared');

    setSubmitting(true);
    try {
      if (hasPrepared) {
        if (!loadedSource || !api) {
          setError('无法复核历史资料，未带入历史候选题。可移除历史项或仅使用手填议题继续开会。');
          return;
        }
        await recheckPrepareSource(api, {
          scope: loadedSource.scope,
          digest: loadedSource.digest,
        });
      }
      const res = armTopics({
        topics: chosen.map((item) => ({
          question: item.question,
          sourceKind: item.sourceKind,
        })),
        includeSelf,
      });
      if (!res.ok) {
        setError(res.message ?? '无法带入本场关注');
        return;
      }
      onArmed?.();
    } catch (err) {
      if (err instanceof PrepareSourceError && err.code === 'STALE') {
        // Clear stale history items ONLY; preserve manual typed drafts untouched.
        setItems((prev) => prev.filter((item) => item.sourceKind !== 'prepared'));
        setError('原历史资料已变化，已撤下历史候选题。手填草稿已保留，请核对后重新带入。');
      } else {
        setError('无法复核历史资料，未带入历史候选题。可清空或仅使用手填议题继续开会。');
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section aria-label="会前关注议题选择" className="space-y-3 rounded-xl border border-hairline bg-surface p-4">
      <header className="flex items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold text-ink-primary">本场关注议题</h4>
          <p className="text-xs text-ink-secondary">
            最多 {MAX_WATCH_TOPICS} 项；编辑历史题后转为本人手填。0 项也可正常开会。
          </p>
        </div>
        {onClose && (
          <Button variant="ghost" size="sm" onClick={onClose}>
            取消
          </Button>
        )}
      </header>

      {skippedCount > 0 && (
        <p className="text-xs text-ink-secondary">
          有 {skippedCount} 项未自动生成安全题干，请按需手填。
        </p>
      )}

      {error && (
        <p role="alert" className="rounded-lg bg-status-danger/10 px-3 py-2 text-xs text-status-danger">
          {error}
        </p>
      )}

      <div className="space-y-2">
        {items.map((item) => (
          <div key={item.id} className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={item.checked}
              aria-label={`选择议题 ${item.question || item.id}`}
              onChange={() => handleToggle(item.id)}
            />
            <input
              type="text"
              value={item.question}
              aria-label="编辑关注议题"
              onChange={(e) => handleEdit(item.id, e.target.value)}
              className="min-w-0 flex-1 rounded-md border border-border-soft bg-canvas px-2 py-1 text-xs text-ink-primary"
            />
            <span className="shrink-0 rounded bg-subtle px-1.5 py-0.5 text-[11px] text-ink-secondary">
              {item.sourceKind === 'prepared' ? '历史' : '手填'}
            </span>
          </div>
        ))}
      </div>

      <div className="flex items-center gap-2">
        <input
          type="text"
          value={typedDraft}
          placeholder="手填一条本场想确认的问题（不读历史）"
          aria-label="手填关注议题"
          onChange={(e) => setTypedDraft(e.target.value)}
          className="min-w-0 flex-1 rounded-md border border-border-soft bg-canvas px-2 py-1 text-xs text-ink-primary"
        />
        <Button size="sm" variant="outline" onClick={handleAddTyped}>
          添加手填
        </Button>
      </div>

      <label className="flex items-center gap-2 text-xs text-ink-secondary">
        <input
          type="checkbox"
          checked={includeSelf}
          onChange={(e) => setIncludeSelf(e.target.checked)}
        />
        本场使用我的定稿发言参与状态核对（默认关闭，会中可随时撤销）
      </label>

      <div className="flex items-center justify-end gap-2">
        <Button size="sm" disabled={submitting} onClick={() => void handleConfirmArm()}>
          {selectedCount > 0 ? `带入本场（${selectedCount}）` : '不带题直接开会'}
        </Button>
      </div>
    </section>
  );
}
