import { describe, expect, it } from 'vitest';
import {
  buildExplanationMarkdown as storeBuildMd,
  clampAudioLevel as storeClamp,
  formatDurationMs as storeFormatDuration,
  normalizeAttempt as storeNormalizeAttempt,
  sortAndDedupeSegments as storeSortSegments,
} from '../src/stores/meetingStore';
import {
  applySegmentFailure,
  buildExplanationMarkdown,
  clampAudioLevel,
  cloneExplanation,
  createEmptyExplanation,
  formatDurationMs,
  hasCompletedExplanation,
  mergeAndDedupeQas,
  normalizeAttempt,
  sortAndDedupeSegments,
  sortAndDedupeUtterances,
  validateReplayFile,
} from '../src/stores/meetingStoreHelpers';
import type { MeetingQaItem, MeetingSegment } from '../src/types/contract';

function makeSegment(id: string, seq: number, startMs: number): MeetingSegment {
  return {
    segment_id: id,
    meeting_id: 'mtg_1',
    seq_num: seq,
    speaker_id: 'spk_1',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    start_ms: startMs,
    end_ms: startMs + 1000,
    raw_text: `文本 ${seq}`,
    utterance_ids: [`u_${seq}`],
    is_merged: false,
    status: 'done',
    explanation: {
      ...createEmptyExplanation(id, 'standard', false),
      content_md: `### 🗣 他在说什么\n内容 ${seq}`,
      model: 'stub',
      sections: {
        talk: `内容 ${seq}`,
        logic: '逻辑',
        relation: '知识库中未找到相关内容',
        questions: '问题？',
      },
    },
  };
}

describe('M21-FE-006 — meetingStoreHelpers 纯模块职责与兼容性', () => {
  it('meetingStore 对外再导出与纯模块函数保持同一引用（调用方零迁移）', () => {
    expect(storeFormatDuration).toBe(formatDurationMs);
    expect(storeClamp).toBe(clampAudioLevel);
    expect(storeNormalizeAttempt).toBe(normalizeAttempt);
    expect(storeSortSegments).toBe(sortAndDedupeSegments);
    expect(storeBuildMd).toBe(buildExplanationMarkdown);
  });

  it('normalizeAttempt / formatDurationMs / clampAudioLevel / validateReplayFile 边界正确', () => {
    expect(normalizeAttempt(undefined)).toBe(1);
    expect(normalizeAttempt(0)).toBe(1);
    expect(normalizeAttempt(2.9)).toBe(2);
    expect(formatDurationMs(3_661_000)).toBe('01:01:01');
    expect(formatDurationMs(-5)).toBe('00:00:00');
    expect(clampAudioLevel(1.5)).toBe(1);
    expect(clampAudioLevel(-0.2)).toBe(0);
    expect(validateReplayFile({ name: 'bad.mp3', size: 100 }).valid).toBe(false);
    expect(validateReplayFile({ name: 'ok.wav', size: 1024 }).valid).toBe(true);
  });

  it('sortAndDedupeUtterances / Segments 与 mergeAndDedupeQas 幂等去重且保留已有解释', () => {
    const utts = sortAndDedupeUtterances([
      { utterance_id: 'u2', meeting_id: 'm', channel: 'loopback', speaker_id: 's', speaker_name: 'a', speaker_color: '#000', start_ms: 200, end_ms: 400, text: '二', is_final: true },
      { utterance_id: 'u1', meeting_id: 'm', channel: 'mic', speaker_id: 's', speaker_name: 'b', speaker_color: '#000', start_ms: 100, end_ms: 200, text: '一', is_final: true },
      { utterance_id: 'u1', meeting_id: 'm', channel: 'mic', speaker_id: 's', speaker_name: 'b', speaker_color: '#000', start_ms: 100, end_ms: 200, text: '一新', is_final: true },
    ]);
    expect(utts.map((u) => u.utterance_id)).toEqual(['u1', 'u2']);
    expect(utts[0].text).toBe('一新');

    const seg = makeSegment('s1', 1, 0);
    const mergedSegs = sortAndDedupeSegments([seg, { ...seg, explanation: null }]);
    expect(mergedSegs).toHaveLength(1);
    expect(mergedSegs[0].explanation?.content_md).toContain('内容 1');

    const qa: MeetingQaItem = {
      ask_id: 'q1',
      meeting_id: 'm',
      segment_id: null,
      selected_text: null,
      question: '问题？',
      answer_md: '旧答案',
      citations: [],
      model: 'stub',
      provider: 'stub',
      is_mock: false,
      status: 'done',
      error_message: null,
      created_at: '2026-12-23T00:00:00Z',
    };
    const mergedQas = mergeAndDedupeQas([qa, { ...qa, question: '', answer_md: '' }]);
    expect(mergedQas[0].question).toBe('问题？');
    expect(mergedQas[0].answer_md).toBe('旧答案');
  });

  it('applySegmentFailure：重生成失败保留快照，首次失败清空半截正文', () => {
    const completed = makeSegment('s1', 1, 0);
    const snapshot = {
      status: completed.status,
      explanation: completed.explanation ? cloneExplanation(completed.explanation) : null,
    };
    expect(hasCompletedExplanation(completed.explanation)).toBe(true);

    const afterRegenFail = applySegmentFailure([completed], 's1', '重生成超时', snapshot, false);
    expect(afterRegenFail[0].status).toBe('done');
    expect(afterRegenFail[0].explanation?.content_md).toContain('内容 1');
    expect(afterRegenFail[0].explanation?.error_message).toBe('重生成超时');

    const partial: MeetingSegment = {
      ...completed,
      segment_id: 's2',
      status: 'streaming',
      explanation: {
        ...createEmptyExplanation('s2', 'standard', false),
        sections: { talk: '半截', logic: '', relation: '', questions: '' },
      },
    };
    const afterFirstFail = applySegmentFailure([partial], 's2', '知识库异常', undefined, false);
    expect(afterFirstFail[0].status).toBe('failed');
    expect(afterFirstFail[0].explanation?.sections.talk).toBe('');
    expect(afterFirstFail[0].explanation?.error_message).toBe('知识库异常');
  });

  it('buildExplanationMarkdown 支持 concise 与 standard 档位输出', () => {
    const seg = makeSegment('s1', 1, 0);
    expect(buildExplanationMarkdown(seg, 'concise')).not.toContain('业务逻辑');
    expect(buildExplanationMarkdown(seg, 'standard')).toContain('业务逻辑');
  });
});
