/**
 * Wave 30 Batch III read-only bookmark 3-way intersection adapter (`M30-FE-003`).
 *
 * Strictly implements `planning/ccr/CCR-038/COACH_RULES.md §2`:
 * - Reads `localStorage[BOOKMARKED_SEGMENTS_STORAGE_KEY]` strictly read-only (zero writes).
 * - Calls `getMeetingSegments(meetingId, signal)` ONLY for explicitly selected meetings.
 * - Never queries unselected meetings even when orphan bookmarks exist (reports `orphanCount` only).
 * - Keys all internal lookups by `(meeting_id, segment_id, utterance_id)`, never by `meeting.title`.
 * - Skips bookmarked segments with empty/unmatched `utterance_ids` (`"缺少可核对原句（已跳过）"`).
 * - Hardened multi-source rule (`L-2`): `seg.is_merged === true || matchedUtterances.length > 1`
 *   ALWAYS requires explicit user click (`requiresExplicitPick: true`, `autoSelectedUtterance: null`).
 * - Zero `useMeetingStore` mutations, zero `localStorage` writes, zero J4 reads/writes.
 */

import type { LineageLoadedMeeting } from './topicScope';
import type { LocalCoreApiClient } from '../services/apiClient';
import { BOOKMARKED_SEGMENTS_STORAGE_KEY } from '../stores/meetingStore';
import type { MeetingSegment, MeetingUtterance } from '../types/contract';

export const SKIPPED_EMPTY_UTTERANCES_MESSAGE = '缺少可核对原句（已跳过）';

export interface StudySourceUtterance {
  key: string; // `${meeting_id}\0${segment_id}\0${utterance_id}`
  meetingId: string;
  meetingTitle: string;
  meetingStartedAt: string | null;
  segmentId: string;
  utteranceId: string;
  row: number;
  speakerId: string;
  speakerName: string;
  startMs: number;
  endMs: number;
  text: string;
  isMergedSegment: boolean;
}

export interface BookmarkedStudySourceItem {
  key: string; // `${meeting_id}\0${segment_id}`
  meetingId: string;
  meetingTitle: string;
  meetingStartedAt: string | null;
  segmentId: string;
  seqNum: number;
  isMerged: boolean;
  requiresExplicitPick: boolean;
  autoSelectedUtterance: StudySourceUtterance | null;
  matchedUtterances: StudySourceUtterance[];
}

export interface SkippedBookmarkedSegment {
  key: string; // `${meeting_id}\0${segment_id}`
  meetingId: string;
  meetingTitle: string;
  segmentId: string;
  reason: 'missing_verifiable_utterance';
  message: string;
}

export interface BookmarkedStudySourcesResult {
  items: BookmarkedStudySourceItem[];
  skippedSegments: SkippedBookmarkedSegment[];
  orphanCount: number;
  fetchedMeetingIds: string[];
}

export type FetchMeetingSegmentsFn = (
  meetingId: string,
  signal?: AbortSignal,
) => Promise<MeetingSegment[]>;

export type MeetingSegmentsReader = Pick<LocalCoreApiClient, 'getMeetingSegments'>;

export interface ResolveBookmarkedStudySourcesParams {
  selectedMeetings: readonly LineageLoadedMeeting[];
  bookmarkedSegmentIds?: Readonly<Record<string, boolean>>;
  api?: MeetingSegmentsReader;
  fetchMeetingSegments?: FetchMeetingSegmentsFn;
  signal?: AbortSignal;
}

export function buildStudySourceUtteranceKey(
  meetingId: string,
  segmentId: string,
  utteranceId: string,
): string {
  return `${meetingId}\0${segmentId}\0${utteranceId}`;
}

/**
 * Strictly read-only parser for `BOOKMARKED_SEGMENTS_STORAGE_KEY`.
 * Never writes, repairs, or deletes any key in `localStorage`.
 */
export function readReadonlyBookmarkMap(
  storage?: Pick<Storage, 'getItem'>,
): Record<string, true> {
  const result: Record<string, true> = {};
  try {
    const target =
      storage ??
      (typeof window !== 'undefined' && window.localStorage ? window.localStorage : null);
    if (!target) return result;
    const raw = target.getItem(BOOKMARKED_SEGMENTS_STORAGE_KEY);
    if (!raw) return result;
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
      return result;
    }
    for (const [segId, flag] of Object.entries(parsed as Record<string, unknown>)) {
      if (segId && flag === true) {
        result[segId] = true;
      }
    }
  } catch {
    return {};
  }
  return result;
}

export function extractActiveBookmarkIds(
  map: Readonly<Record<string, boolean | undefined>> | null | undefined,
): Set<string> {
  const ids = new Set<string>();
  if (!map) return ids;
  for (const [segId, active] of Object.entries(map)) {
    if (segId && active === true) {
      ids.add(segId);
    }
  }
  return ids;
}

function buildFinalUtteranceMap(
  meetingId: string,
  utterances: readonly MeetingUtterance[],
): Map<string, { utterance: MeetingUtterance; row: number }> {
  const map = new Map<string, { utterance: MeetingUtterance; row: number }>();
  for (let row = 0; row < utterances.length; row += 1) {
    const u = utterances[row]!;
    if (u.meeting_id !== meetingId) continue;
    const isFinal = (u as { is_final?: boolean }).is_final !== false;
    if (!isFinal) continue;
    if (typeof u.text !== 'string' || u.text.trim().length === 0) continue;
    if (!u.utterance_id || map.has(u.utterance_id)) continue;
    map.set(u.utterance_id, { utterance: u, row });
  }
  return map;
}

/**
 * Computes strictly read-only 3-way intersection:
 * `SelectedMeetings ∩ BookmarkedSegments ∩ FinalUtterances`.
 */
export async function resolveBookmarkedStudySources(
  params: ResolveBookmarkedStudySourcesParams,
): Promise<BookmarkedStudySourcesResult> {
  const {
    selectedMeetings,
    bookmarkedSegmentIds,
    api,
    fetchMeetingSegments,
    signal,
  } = params;

  const readSegments: FetchMeetingSegmentsFn | null =
    fetchMeetingSegments ?? (api ? (meetingId, sig) => api.getMeetingSegments(meetingId, sig) : null);

  const activeBookmarks =
    bookmarkedSegmentIds !== undefined
      ? extractActiveBookmarkIds(bookmarkedSegmentIds)
      : extractActiveBookmarkIds(readReadonlyBookmarkMap());

  if (selectedMeetings.length === 0 || activeBookmarks.size === 0 || !readSegments) {
    return {
      items: [],
      skippedSegments: [],
      orphanCount: activeBookmarks.size,
      fetchedMeetingIds: [],
    };
  }

  const items: BookmarkedStudySourceItem[] = [];
  const skippedSegments: SkippedBookmarkedSegment[] = [];
  const matchedBookmarkIds = new Set<string>();
  const fetchedMeetingIds: string[] = [];

  for (const loaded of selectedMeetings) {
    signal?.throwIfAborted();
    const meetingId = loaded.meeting.id;
    const meetingTitle = (loaded.meeting.title ?? '').trim() || '未命名会议';
    const meetingStartedAt = loaded.meeting.started_at ?? null;

    fetchedMeetingIds.push(meetingId);
    const segments = await readSegments(meetingId, signal);
    signal?.throwIfAborted();

    const finalUttMap = buildFinalUtteranceMap(meetingId, loaded.utterances);

    for (const seg of segments) {
      // Strictly key by meeting_id — never match across meetings by title.
      if (!seg || seg.meeting_id !== meetingId) continue;
      if (!activeBookmarks.has(seg.segment_id)) continue;

      matchedBookmarkIds.add(seg.segment_id);
      const itemKey = `${meetingId}\0${seg.segment_id}`;
      const rawUttIds = Array.isArray(seg.utterance_ids) ? seg.utterance_ids : [];

      const seenUttIds = new Set<string>();
      const matchedUtterances: StudySourceUtterance[] = [];
      for (const uttId of rawUttIds) {
        if (!uttId || seenUttIds.has(uttId)) continue;
        seenUttIds.add(uttId);
        const found = finalUttMap.get(uttId);
        if (!found) continue;
        const u = found.utterance;
        matchedUtterances.push({
          key: buildStudySourceUtteranceKey(meetingId, seg.segment_id, u.utterance_id),
          meetingId,
          meetingTitle,
          meetingStartedAt,
          segmentId: seg.segment_id,
          utteranceId: u.utterance_id,
          row: found.row,
          speakerId: u.speaker_id ?? '',
          speakerName: u.speaker_name || u.speaker_id || '未知发言人',
          startMs: u.start_ms,
          endMs: u.end_ms,
          text: u.text,
          isMergedSegment: Boolean(seg.is_merged),
        });
      }

      if (rawUttIds.length === 0 || matchedUtterances.length === 0) {
        skippedSegments.push({
          key: itemKey,
          meetingId,
          meetingTitle,
          segmentId: seg.segment_id,
          reason: 'missing_verifiable_utterance',
          message: SKIPPED_EMPTY_UTTERANCES_MESSAGE,
        });
        continue;
      }

      const requiresExplicitPick = Boolean(seg.is_merged) || matchedUtterances.length > 1;
      items.push({
        key: itemKey,
        meetingId,
        meetingTitle,
        meetingStartedAt,
        segmentId: seg.segment_id,
        seqNum: seg.seq_num,
        isMerged: Boolean(seg.is_merged),
        requiresExplicitPick,
        autoSelectedUtterance: requiresExplicitPick ? null : matchedUtterances[0]!,
        matchedUtterances,
      });
    }
  }

  let orphanCount = 0;
  for (const segId of activeBookmarks) {
    if (!matchedBookmarkIds.has(segId)) {
      orphanCount += 1;
    }
  }

  items.sort((a, b) => {
    if (a.meetingId !== b.meetingId) return a.meetingId < b.meetingId ? -1 : 1;
    if (a.seqNum !== b.seqNum) return a.seqNum - b.seqNum;
    return a.segmentId < b.segmentId ? -1 : a.segmentId > b.segmentId ? 1 : 0;
  });

  skippedSegments.sort((a, b) => {
    if (a.meetingId !== b.meetingId) return a.meetingId < b.meetingId ? -1 : 1;
    return a.segmentId < b.segmentId ? -1 : a.segmentId > b.segmentId ? 1 : 0;
  });

  return {
    items,
    skippedSegments,
    orphanCount,
    fetchedMeetingIds,
  };
}
