// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ExplainCardStream } from '../src/components/meeting/ExplainCardStream';
import { RightContextPanel } from '../src/components/meeting/RightContextPanel';
import { TooltipProvider } from '../src/components/ui';
import type { MeetingQaItem, MeetingSegment } from '../src/types/contract';

function makeSegment(
  id: string,
  seqNum: number,
  status: MeetingSegment['status'],
  sections: Partial<{ talk: string; logic: string; relation: string; questions: string }> = {},
): MeetingSegment {
  return {
    segment_id: id,
    meeting_id: 'mtg_scroll',
    seq_num: seqNum,
    speaker_id: 'spk_other',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    start_ms: seqNum * 1000,
    end_ms: seqNum * 1000 + 800,
    raw_text: `发言 ${seqNum}`,
    utterance_ids: [`utt_${seqNum}`],
    is_merged: false,
    status,
    explanation: {
      segment_id: id,
      verbosity: 'standard',
      sections: {
        talk: sections.talk ?? '',
        logic: sections.logic ?? '',
        relation: sections.relation ?? '',
        questions: sections.questions ?? '',
      },
      content_md: '',
      citations: [],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: false,
      latency_ms: 10,
      feedback: 0,
      error_message: null,
    },
  };
}

function mockScrollMetrics(
  el: HTMLElement,
  metrics: { scrollHeight: number; clientHeight: number; scrollTop?: number },
): void {
  Object.defineProperty(el, 'scrollHeight', {
    configurable: true,
    value: metrics.scrollHeight,
  });
  Object.defineProperty(el, 'clientHeight', {
    configurable: true,
    value: metrics.clientHeight,
  });
  if (metrics.scrollTop !== undefined) {
    el.scrollTop = metrics.scrollTop;
  }
}

describe('M7-FE-002: RAG streaming follow scroll (jsdom unit/DOM behavior)', () => {
  const originalRaf = window.requestAnimationFrame;
  const originalCancelRaf = window.cancelAnimationFrame;

  beforeEach(() => {
    window.requestAnimationFrame = ((cb: FrameRequestCallback) => {
      cb(0);
      return 1;
    }) as typeof window.requestAnimationFrame;
    window.cancelAnimationFrame = vi.fn();
  });

  afterEach(() => {
    window.requestAnimationFrame = originalRaf;
    window.cancelAnimationFrame = originalCancelRaf;
  });

  it('keeps a reviewed segment pinned, binds its ask, and can switch back to the complete stream', () => {
    const ask = vi.fn();
    const view = (segments: MeetingSegment[]) => (
      <TooltipProvider>
        <ExplainCardStream paged segments={segments} utterances={[]} verbosity="standard"
          explainingNow={false} regeneratingSegmentIds={{}} feedbackSubmittingIds={{}} canTriggerExplain
          onChangeVerbosity={vi.fn()} onExplainNow={vi.fn()} onRegenerate={vi.fn()}
          onFeedback={vi.fn()} onAskSegment={ask} onClickCitation={vi.fn()} />
      </TooltipProvider>
    );
    const a = makeSegment('a', 1, 'done', { talk: '第一段' });
    const b = makeSegment('b', 2, 'done', { talk: '第二段' });
    const c = makeSegment('c', 3, 'streaming', { talk: '第三段' });
    const { rerender } = render(view([b, a]));
    expect(screen.getByTestId('segment-card-b')).toBeVisible();
    expect(screen.queryByTestId('segment-card-a')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '上一段' }));
    rerender(view([a, b, c]));
    fireEvent.click(screen.getByRole('button', { name: '追问原卡' }));
    expect(ask).toHaveBeenCalledWith(a);
    expect(screen.getByRole('button', { name: '上一段' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: '下一段' }));
    fireEvent.click(screen.getByRole('button', { name: '下一段' }));
    expect(screen.getByTestId('segment-card-c')).toHaveAttribute('data-follow-target', 'true');
    fireEvent.click(screen.getByRole('button', { name: '连续滚动查看' }));
    expect(screen.getAllByTestId(/^segment-card-/)).toHaveLength(3);
  });

  it('aligns new streaming card header, follows section switch, pauses on scroll up, resumes on button click, and stops when done', () => {
    const scrollToSpy = vi.fn(function (this: HTMLElement, opts?: ScrollToOptions | number) {
      if (typeof opts === 'object' && opts && typeof opts.top === 'number') {
        this.scrollTop = opts.top;
      }
    });

    const seg1 = makeSegment('seg_1', 1, 'streaming', { talk: '第一段复述' });
    const baseProps = {
      utterances: [],
      verbosity: 'standard' as const,
      explainingNow: false,
      regeneratingSegmentIds: {},
      feedbackSubmittingIds: {},
      canTriggerExplain: true,
      onChangeVerbosity: vi.fn(),
      onExplainNow: vi.fn(),
      onRegenerate: vi.fn(),
      onFeedback: vi.fn(),
      onAskSegment: vi.fn(),
      onClickCitation: vi.fn(),
    };

    const { rerender } = render(
      <TooltipProvider>
        <ExplainCardStream {...baseProps} segments={[seg1]} />
      </TooltipProvider>,
    );

    const list = screen.getByTestId('explain-card-list');
    list.scrollTo = scrollToSpy as unknown as typeof list.scrollTo;
    mockScrollMetrics(list, { scrollHeight: 1400, clientHeight: 400, scrollTop: 0 });

    const card1 = screen.getByTestId('segment-card-seg_1');
    Object.defineProperty(card1, 'offsetTop', { configurable: true, value: 300 });
    Object.defineProperty(card1, 'offsetHeight', { configurable: true, value: 500 });

    const logicSec = screen.getByTestId('segment-section-logic-seg_1');
    Object.defineProperty(logicSec, 'offsetTop', { configurable: true, value: 520 });
    Object.defineProperty(logicSec, 'offsetHeight', { configurable: true, value: 360 });

    // 1. Section switch talk -> logic aligns logic section header near top
    rerender(
      <TooltipProvider>
        <ExplainCardStream
          {...baseProps}
          segments={[
            makeSegment('seg_1', 1, 'streaming', {
              talk: '第一段复述',
              logic: '业务逻辑第一行',
            }),
          ]}
        />
      </TooltipProvider>,
    );
    expect(scrollToSpy).toHaveBeenCalled();

    // 2. Simulate user scrolling up past pause threshold (>96px above target bottom)
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 2000);
    list.scrollTop = 500;
    fireEvent.scroll(list);
    list.scrollTop = 100;
    fireEvent.scroll(list);

    // Next delta arrives while paused -> must NOT pull user back, shows resume button
    scrollToSpy.mockClear();
    rerender(
      <TooltipProvider>
        <ExplainCardStream
          {...baseProps}
          segments={[
            makeSegment('seg_1', 1, 'streaming', {
              talk: '第一段复述',
              logic: '业务逻辑第一行\n更多流式内容',
            }),
          ]}
        />
      </TooltipProvider>,
    );
    expect(scrollToSpy).not.toHaveBeenCalled();
    const resumeBtn = screen.getByTestId('explain-resume-follow-btn');
    expect(resumeBtn).toBeTruthy();

    // 3. Clicking "回到最新" resumes following and scrolls to active section bottom
    act(() => {
      fireEvent.click(resumeBtn);
    });
    expect(scrollToSpy).toHaveBeenCalled();
    expect(screen.queryByTestId('explain-resume-follow-btn')).toBeNull();

    // 4. Stream done -> stops auto-scrolling and keeps current position
    scrollToSpy.mockClear();
    rerender(
      <TooltipProvider>
        <ExplainCardStream
          {...baseProps}
          segments={[
            makeSegment('seg_1', 1, 'done', {
              talk: '第一段复述',
              logic: '业务逻辑完成',
            }),
          ]}
        />
      </TooltipProvider>,
    );
    expect(scrollToSpy).not.toHaveBeenCalled();
    nowSpy.mockRestore();
  });

  it('pins to latest active segment during 2-way concurrency and allows click-to-switch', () => {
    const seg1 = makeSegment('seg_1', 1, 'streaming', { talk: '段1' });
    const seg2 = makeSegment('seg_2', 2, 'streaming', { talk: '段2' });

    render(
      <TooltipProvider>
        <ExplainCardStream
          segments={[seg1, seg2]}
          utterances={[]}
          verbosity="standard"
          explainingNow={false}
          regeneratingSegmentIds={{}}
          feedbackSubmittingIds={{}}
          canTriggerExplain
          onChangeVerbosity={vi.fn()}
          onExplainNow={vi.fn()}
          onRegenerate={vi.fn()}
          onFeedback={vi.fn()}
          onAskSegment={vi.fn()}
          onClickCitation={vi.fn()}
        />
      </TooltipProvider>,
    );

    expect(screen.getByTestId('segment-card-seg_2').getAttribute('data-follow-target')).toBe('true');
    expect(screen.getByTestId('segment-card-seg_1').getAttribute('data-follow-target')).toBe('false');

    // Clicking seg_1 switches follow target to seg_1
    fireEvent.click(screen.getByTestId('segment-card-seg_1'));
    expect(screen.getByTestId('segment-card-seg_1').getAttribute('data-follow-target')).toBe('true');
    expect(screen.getByTestId('segment-card-seg_2').getAttribute('data-follow-target')).toBe('false');
  });

  it('reuses streaming follow & user pause/resume in RightContextPanel Q&A', () => {
    const qa: MeetingQaItem = {
      ask_id: 'ask_1',
      meeting_id: 'mtg_scroll',
      segment_id: null,
      selected_text: null,
      question: '这个逻辑怎么处理？',
      answer_md: '正在回答第一句',
      citations: [],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      status: 'streaming',
    };

    const { rerender } = render(
      <TooltipProvider>
        <RightContextPanel
          activeTab="ask"
          qas={[qa]}
          preview={{
            loading: false,
            docId: null,
            highlightChunkId: null,
            data: null,
            error: null,
          }}
          onChangeTab={vi.fn()}
          onClickCitation={vi.fn()}
        />
      </TooltipProvider>,
    );

    const list = screen.getByTestId('ask-conversation-list');
    mockScrollMetrics(list, { scrollHeight: 1200, clientHeight: 350, scrollTop: 600 });

    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 2000);
    fireEvent.scroll(list);
    list.scrollTop = 100;
    fireEvent.scroll(list);

    rerender(
      <TooltipProvider>
        <RightContextPanel
          activeTab="ask"
          qas={[{ ...qa, answer_md: '正在回答第一句\n继续流式输出更多内容' }]}
          preview={{
            loading: false,
            docId: null,
            highlightChunkId: null,
            data: null,
            error: null,
          }}
          onChangeTab={vi.fn()}
          onClickCitation={vi.fn()}
        />
      </TooltipProvider>,
    );

    const resumeBtn = screen.getByTestId('ask-resume-follow-btn');
    expect(resumeBtn).toBeTruthy();
    fireEvent.click(resumeBtn);
    expect(screen.queryByTestId('ask-resume-follow-btn')).toBeNull();
    nowSpy.mockRestore();
  });
});
