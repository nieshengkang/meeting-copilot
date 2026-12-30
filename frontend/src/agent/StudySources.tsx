/**
 * Wave 30 Batch III read-only bookmarked study source selector UI (`M30-FE-003`).
 *
 * Strictly enforces `planning/ccr/CCR-038/COACH_RULES.md §2`:
 * - Subscribes read-only to `useMeetingStore((s) => s.bookmarkedSegmentIds)` for same-window
 *   instant invalidation (ZERO store write methods called).
 * - Listens to `window` `'storage'` events (`key === null || key === BOOKMARKED_SEGMENTS_STORAGE_KEY`)
 *   for cross-window instant invalidation.
 * - Immediately aborts in-flight `/segments` requests and clears selected study utterances
 *   on meeting deletion, selection change, topic change, bookmark removal, or unmount.
 * - Hardened multi-source rule (`L-2`): merged or multi-utterance segments never auto-pick `[0]`;
 *   user must explicitly click one specific utterance.
 * - Zero `localStorage` writes, zero J4 calls.
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  extractActiveBookmarkIds,
  readReadonlyBookmarkMap,
  resolveBookmarkedStudySources,
  type BookmarkedStudySourcesResult,
  type FetchMeetingSegmentsFn,
  type MeetingSegmentsReader,
  type StudySourceUtterance,
} from './bookmarkAdapter';
import type { LineageLoadedMeeting } from './topicScope';
import {
  BOOKMARKED_SEGMENTS_STORAGE_KEY,
  useMeetingStore,
} from '../stores/meetingStore';

export interface StudySourcesProps {
  selectedMeetings: readonly LineageLoadedMeeting[];
  topic?: string;
  selectedUtteranceKey?: string | null;
  api?: MeetingSegmentsReader;
  fetchMeetingSegments?: FetchMeetingSegmentsFn;
  onSelectStudyUtterance?: (utterance: StudySourceUtterance | null) => void;
}

function formatOffsetMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function hashStringFnv1a(input: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, '0');
}

export const StudySources: React.FC<StudySourcesProps> = ({
  selectedMeetings,
  topic = '',
  selectedUtteranceKey,
  api,
  fetchMeetingSegments,
  onSelectStudyUtterance,
}) => {
  // Strictly read-only store subscription (zero mutations).
  const storeBookmarks = useMeetingStore((s) => s.bookmarkedSegmentIds);
  const [storageRevision, setStorageRevision] = useState(0);
  const [externalStorageBookmarks, setExternalStorageBookmarks] = useState<Record<
    string,
    true
  > | null>(null);

  const [result, setResult] = useState<BookmarkedStudySourcesResult>({
    items: [],
    skippedSegments: [],
    orphanCount: 0,
    fetchedMeetingIds: [],
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [internalSelectedKey, setInternalSelectedKey] = useState<string | null>(null);

  const requestGenRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const onSelectRef = useRef(onSelectStudyUtterance);
  onSelectRef.current = onSelectStudyUtterance;
  const apiRef = useRef(api);
  apiRef.current = api;
  const fetchRef = useRef(fetchMeetingSegments);
  fetchRef.current = fetchMeetingSegments;
  const hasSegmentReader = Boolean(api || fetchMeetingSegments);

  const activeSelectedKey =
    selectedUtteranceKey !== undefined ? selectedUtteranceKey : internalSelectedKey;
  const activeSelectedKeyRef = useRef<string | null>(activeSelectedKey);
  activeSelectedKeyRef.current = activeSelectedKey;

  // Cross-window read-only invalidation listener.
  useEffect(() => {
    const handleStorage = (event: StorageEvent) => {
      if (event.key !== null && event.key !== BOOKMARKED_SEGMENTS_STORAGE_KEY) {
        return;
      }
      setExternalStorageBookmarks(readReadonlyBookmarkMap());
      setStorageRevision((r) => r + 1);
    };
    window.addEventListener('storage', handleStorage);
    return () => window.removeEventListener('storage', handleStorage);
  }, []);

  // When same-window store updates, clear external snapshot override so store leads.
  useEffect(() => {
    setExternalStorageBookmarks(null);
  }, [storeBookmarks]);

  const effectiveBookmarkMap = useMemo<Record<string, boolean>>(() => {
    if (externalStorageBookmarks !== null) {
      return externalStorageBookmarks;
    }
    return storeBookmarks;
  }, [externalStorageBookmarks, storeBookmarks]);

  const bookmarkSignature = useMemo(() => {
    const ids = [...extractActiveBookmarkIds(effectiveBookmarkMap)].sort();
    return ids.join('\0');
  }, [effectiveBookmarkMap]);

  const scopeSignature = useMemo(() => {
    const meetingSig = selectedMeetings
      .map((m) => {
        const uttDigest = hashStringFnv1a(
          m.utterances
            .map((u) => {
              const isFinal = (u as { is_final?: boolean }).is_final !== false ? '1' : '0';
              return `${u.utterance_id}\x02${isFinal}\x02${u.text ?? ''}`;
            })
            .join('\x01'),
        );
        return `${m.meeting.id}:${m.meeting.started_at ?? ''}:${m.utterances.length}:${uttDigest}`;
      })
      .sort()
      .join('|');
    return `${meetingSig}::${topic.normalize('NFKC').trim()}`;
  }, [selectedMeetings, topic]);

  const prevScopeRef = useRef(scopeSignature);

  // Immediately invalidate active selection whenever scope/topic changes.
  useEffect(() => {
    if (prevScopeRef.current !== scopeSignature) {
      prevScopeRef.current = scopeSignature;
      setInternalSelectedKey(null);
      setResult({ items: [], skippedSegments: [], orphanCount: 0, fetchedMeetingIds: [] });
      onSelectRef.current?.(null);
    }
  }, [scopeSignature]);

  // Immediately clear active selection if its bookmark or meeting disappeared.
  useEffect(() => {
    if (!activeSelectedKey) return;
    const [selMeetingId, selSegId] = activeSelectedKey.split('\0');
    const meetingStillSelected = selectedMeetings.some((m) => m.meeting.id === selMeetingId);
    const bookmarkStillActive = Boolean(selSegId && effectiveBookmarkMap[selSegId] === true);
    if (!meetingStillSelected || !bookmarkStillActive) {
      setInternalSelectedKey(null);
      onSelectRef.current?.(null);
    }
  }, [activeSelectedKey, selectedMeetings, effectiveBookmarkMap]);

  // Fetch /segments ONLY for explicitly selected meetings with abort + generation guard.
  useEffect(() => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const gen = requestGenRef.current + 1;
    requestGenRef.current = gen;

    const activeIds = extractActiveBookmarkIds(effectiveBookmarkMap);
    if (selectedMeetings.length === 0 || activeIds.size === 0) {
      setLoading(false);
      setError(null);
      setResult({
        items: [],
        skippedSegments: [],
        orphanCount: activeIds.size,
        fetchedMeetingIds: [],
      });
      setInternalSelectedKey(null);
      onSelectRef.current?.(null);
      return () => {
        controller.abort();
      };
    }

    setLoading(true);
    setError(null);

    resolveBookmarkedStudySources({
      selectedMeetings,
      bookmarkedSegmentIds: effectiveBookmarkMap,
      api: apiRef.current,
      fetchMeetingSegments: fetchRef.current,
      signal: controller.signal,
    })
      .then((next) => {
        if (requestGenRef.current !== gen || controller.signal.aborted) return;
        setResult(next);
        setLoading(false);
        setError(null);

        const latestSelectedKey = activeSelectedKeyRef.current;
        if (latestSelectedKey) {
          const stillExists = next.items.some((item) =>
            item.matchedUtterances.some((u) => u.key === latestSelectedKey),
          );
          if (!stillExists) {
            setInternalSelectedKey(null);
            onSelectRef.current?.(null);
          }
        }
      })
      .catch(() => {
        if (requestGenRef.current !== gen || controller.signal.aborted) return;
        setLoading(false);
        setError('加载已选会议标疑段失败，请重试。');
        setResult({ items: [], skippedSegments: [], orphanCount: activeIds.size, fetchedMeetingIds: [] });
        setInternalSelectedKey(null);
        onSelectRef.current?.(null);
      });

    return () => {
      controller.abort();
    };
    // `storageRevision` triggers re-read after cross-window storage events; `apiRef`/`fetchRef`
    // avoid abort/refetch loops when parent components pass inline callbacks (#9).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scopeSignature, bookmarkSignature, storageRevision, hasSegmentReader]);

  const handlePickUtterance = (utterance: StudySourceUtterance) => {
    setInternalSelectedKey(utterance.key);
    onSelectStudyUtterance?.(utterance);
  };

  return (
    <section
      aria-label="标疑复习来源"
      data-testid="w30-study-sources"
      data-orphan-count={result.orphanCount}
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-800"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-slate-900">标疑复习来源（只读）</h2>
        {result.orphanCount > 0 ? (
          <span
            data-testid="w30-study-orphan-count"
            className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-600"
          >
            另有 {result.orphanCount} 条非已选会议收藏未加载
          </span>
        ) : null}
      </div>

      {loading ? (
        <p data-testid="w30-study-loading" className="text-xs text-slate-500">
          正在核对已选会议的标疑交集…
        </p>
      ) : null}

      {error ? (
        <p role="alert" data-testid="w30-study-error" className="text-xs text-rose-700">
          {error}
        </p>
      ) : null}

      {!loading && !error && result.items.length === 0 && result.skippedSegments.length === 0 ? (
        <p data-testid="w30-study-empty" className="text-xs text-slate-500">
          当前已选会议内暂无匹配的标疑段。
        </p>
      ) : null}

      {result.items.length > 0 ? (
        <ul className="space-y-3" aria-label="可核对标疑段">
          {result.items.map((item) => (
            <li
              key={item.key}
              data-testid={`w30-study-item-${item.meetingId}-${item.segmentId}`}
              data-requires-explicit-pick={String(item.requiresExplicitPick)}
              className="rounded-md border border-slate-200 p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
                <span>
                  {item.meetingTitle} · ID: {item.meetingId}
                  {item.meetingStartedAt ? ` · ${item.meetingStartedAt}` : ''}
                </span>
                {item.requiresExplicitPick ? (
                  <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-800">
                    合并/多句段，请显式点选原句
                  </span>
                ) : null}
              </div>

              {item.requiresExplicitPick ? (
                <p className="mt-1.5 text-xs text-amber-800">
                  该收藏段包含多条或合并发言，请显式选择单条原句后再生成复习题。
                </p>
              ) : null}

              <div className="mt-2 space-y-1.5">
                {item.matchedUtterances.map((utt) => {
                  const selected = activeSelectedKey === utt.key;
                  return (
                    <div
                      key={utt.key}
                      className={`flex flex-wrap items-center justify-between gap-2 rounded border px-2.5 py-1.5 text-xs ${
                        selected
                          ? 'border-sky-500 bg-sky-50 text-sky-900'
                          : 'border-slate-100 bg-slate-50 text-slate-700'
                      }`}
                    >
                      <span className="min-w-0 flex-1">
                        [{utt.speakerName} · {formatOffsetMs(utt.startMs)}] {utt.text}
                      </span>
                      <button
                        type="button"
                        data-testid={`w30-pick-utt-${utt.meetingId}-${utt.segmentId}-${utt.utteranceId}`}
                        aria-pressed={selected}
                        onClick={() => handlePickUtterance(utt)}
                        className={`shrink-0 rounded border px-2 py-0.5 text-xs font-medium ${
                          selected
                            ? 'border-sky-600 bg-sky-600 text-white'
                            : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        {selected ? '已选原句' : '选为复习原句'}
                      </button>
                    </div>
                  );
                })}
              </div>
            </li>
          ))}
        </ul>
      ) : null}

      {result.skippedSegments.length > 0 ? (
        <ul className="space-y-1.5" aria-label="已跳过标疑段">
          {result.skippedSegments.map((skip) => (
            <li
              key={skip.key}
              data-testid={`w30-study-skip-${skip.meetingId}-${skip.segmentId}`}
              className="rounded-md border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-600"
            >
              {skip.meetingTitle} · ID: {skip.meetingId} · 段 {skip.segmentId}：{skip.message}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
};

export default StudySources;
