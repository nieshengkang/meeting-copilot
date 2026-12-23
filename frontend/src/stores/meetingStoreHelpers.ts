/**
 * Pure, side-effect-free helper utilities extracted from `meetingStore.ts` (M21-FE-006).
 *
 * Boundary rules:
 * - Zero Zustand store imports (no circular dependencies).
 * - Zero Node / Electron imports (renderer-safe).
 * - Re-exported by `meetingStore.ts` so existing callers require zero migration.
 */
import {
  REPLAY_ALLOWED_FILE_EXTENSIONS,
  REPLAY_MAX_FILE_SIZE_BYTES,
  type ExplainVerbosity,
  type MeetingQaItem,
  type MeetingSegment,
  type MeetingUtterance,
  type SegmentExplanation,
  type SegmentStatus,
} from '../types/contract';

export interface ReplayFileValidationResult {
  valid: boolean;
  code?: 'UNSUPPORTED_AUDIO_FORMAT' | 'FILE_TOO_LARGE';
  message?: string;
}

/** Segment state captured right before a regenerate starts, restored when the regenerate fails. */
export interface RegenerateSnapshot {
  explanation: SegmentExplanation | null;
  status: SegmentStatus;
}

export function formatDurationMs(ms: number): string {
  const safeMs = Number.isFinite(ms) && ms > 0 ? Math.floor(ms) : 0;
  const totalSeconds = Math.floor(safeMs / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return [hours, minutes, seconds].map((n) => String(n).padStart(2, '0')).join(':');
}

export function clampAudioLevel(level: number | undefined): number {
  if (typeof level !== 'number' || !Number.isFinite(level)) {
    return 0;
  }
  return Math.min(1, Math.max(0, level));
}

export function validateReplayFile(
  file: Pick<File, 'name' | 'size'>,
): ReplayFileValidationResult {
  const lowerName = file.name.trim().toLowerCase();
  const hasAllowedExt = REPLAY_ALLOWED_FILE_EXTENSIONS.some((ext) =>
    lowerName.endsWith(ext),
  );
  if (!hasAllowedExt) {
    return {
      valid: false,
      code: 'UNSUPPORTED_AUDIO_FORMAT',
      message: `不支持的模拟音频格式「${file.name}」，仅支持 PCM .wav 或 .json 剧本文件`,
    };
  }
  if (file.size > REPLAY_MAX_FILE_SIZE_BYTES) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    return {
      valid: false,
      code: 'FILE_TOO_LARGE',
      message: `文件「${file.name}」大小 ${sizeMb} MB，超过 50 MB 上限`,
    };
  }
  return { valid: true };
}

export function sortAndDedupeUtterances(items: MeetingUtterance[]): MeetingUtterance[] {
  const byId = new Map<string, MeetingUtterance>();
  for (const item of items) {
    byId.set(item.utterance_id, item);
  }
  return Array.from(byId.values()).sort((a, b) => {
    if (a.start_ms !== b.start_ms) {
      return a.start_ms - b.start_ms;
    }
    if (a.end_ms !== b.end_ms) {
      return a.end_ms - b.end_ms;
    }
    return a.utterance_id.localeCompare(b.utterance_id);
  });
}

export function createEmptyExplanation(
  segmentId: string,
  verbosity: ExplainVerbosity = 'standard',
  isMock = false,
): SegmentExplanation {
  return {
    segment_id: segmentId,
    verbosity,
    sections: {
      talk: '',
      logic: '',
      relation: '',
      questions: '',
    },
    content_md: '',
    citations: [],
    model: '',
    provider: isMock ? 'mock' : '',
    is_mock: isMock,
    used_fallback: false,
    latency_ms: 0,
    feedback: 0,
    error_message: null,
  };
}

/** Normalize an optional `attempt` (Contract 04 §4.2 / CCR-015); absent or invalid means attempt 1. */
export function normalizeAttempt(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 1
    ? Math.floor(value)
    : 1;
}

/** A finalized / persisted explanation, as opposed to a half-streamed one (sections only). */
export function hasCompletedExplanation(
  exp: SegmentExplanation | null | undefined,
): exp is SegmentExplanation {
  return Boolean(
    exp &&
      (exp.content_md.trim() !== '' || exp.model.trim() !== '' || exp.citations.length > 0),
  );
}

export function cloneExplanation(exp: SegmentExplanation): SegmentExplanation {
  return { ...exp, sections: { ...exp.sections }, citations: [...exp.citations] };
}

/**
 * Apply a terminal failure to one segment (M17-FE-001).
 * - With a regenerate snapshot: restore the previous explanation so a usable one is never lost,
 *   and surface the failure through `error_message` as a non-blocking notice.
 * - Without a snapshot but with a completed explanation on screen: keep it with a transient notice.
 * - Otherwise (first explain failed): drop half-streamed sections and keep only `error_message`.
 */
export function applySegmentFailure(
  segments: MeetingSegment[],
  segmentId: string,
  message: string,
  snapshot: RegenerateSnapshot | undefined,
  isMock: boolean,
): MeetingSegment[] {
  return segments.map((seg) => {
    if (seg.segment_id !== segmentId) {
      return seg;
    }
    if (snapshot) {
      if (snapshot.status === 'done' && snapshot.explanation) {
        return {
          ...seg,
          status: 'done',
          explanation: { ...snapshot.explanation, error_message: message },
        };
      }
      return {
        ...seg,
        status: 'failed',
        explanation: {
          ...createEmptyExplanation(segmentId, 'standard', isMock),
          error_message: message,
        },
      };
    }
    if (hasCompletedExplanation(seg.explanation)) {
      return {
        ...seg,
        status: 'done',
        explanation: { ...seg.explanation, error_message: message },
      };
    }
    return {
      ...seg,
      status: 'failed',
      explanation: {
        ...(seg.explanation ?? createEmptyExplanation(segmentId, 'standard', isMock)),
        sections: { talk: '', logic: '', relation: '', questions: '' },
        content_md: '',
        citations: [],
        error_message: message,
      },
    };
  });
}

export function sortAndDedupeSegments(items: MeetingSegment[]): MeetingSegment[] {
  const byId = new Map<string, MeetingSegment>();
  for (const item of items) {
    const prev = byId.get(item.segment_id);
    if (!prev) {
      byId.set(item.segment_id, item);
    } else {
      byId.set(item.segment_id, {
        ...prev,
        ...item,
        explanation: item.explanation ?? prev.explanation,
      });
    }
  }
  return Array.from(byId.values()).sort((a, b) => {
    if (a.seq_num !== b.seq_num) {
      return a.seq_num - b.seq_num;
    }
    if (a.start_ms !== b.start_ms) {
      return a.start_ms - b.start_ms;
    }
    return a.segment_id.localeCompare(b.segment_id);
  });
}

export function mergeAndDedupeQas(items: MeetingQaItem[]): MeetingQaItem[] {
  const byId = new Map<string, MeetingQaItem>();
  for (const item of items) {
    const prev = byId.get(item.ask_id);
    if (!prev) {
      byId.set(item.ask_id, item);
    } else {
      byId.set(item.ask_id, {
        ...prev,
        ...item,
        question: item.question || prev.question,
        answer_md: item.answer_md || prev.answer_md,
        citations:
          item.citations && item.citations.length > 0 ? item.citations : prev.citations,
      });
    }
  }
  return Array.from(byId.values());
}

export function buildExplanationMarkdown(
  segment: MeetingSegment,
  verbosity: ExplainVerbosity = 'standard',
): string {
  const exp = segment.explanation;
  if (!exp) {
    return segment.raw_text;
  }
  const lines: string[] = [
    `## 发言解释 #${segment.seq_num} [${formatDurationMs(segment.start_ms)}] ${segment.speaker_name}`,
    `> 原文：${segment.raw_text}`,
    '',
    '### 🗣 他在说什么',
    exp.sections.talk || '（暂无）',
  ];

  if (verbosity !== 'concise') {
    lines.push(
      '',
      '### 🧩 业务逻辑',
      exp.sections.logic || '（暂无）',
      '',
      '### 📚 和以往需求的关系',
      exp.sections.relation || '知识库中未找到相关内容',
    );
  }

  lines.push('', '### ❓ 你可以问', exp.sections.questions || '（暂无）');

  if (exp.citations && exp.citations.length > 0) {
    lines.push('', '### 📎 关联知识库出处');
    for (const cit of exp.citations) {
      lines.push(`- 📎 ${cit.doc_name} › ${cit.heading_path}`);
    }
  }

  return lines.join('\n');
}
