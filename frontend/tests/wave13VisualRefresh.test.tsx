import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { BottomStatusBar } from '../src/components/BottomStatusBar';
import { ExplainCardStream } from '../src/components/meeting/ExplainCardStream';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { TranscriptPanel } from '../src/components/meeting/TranscriptPanel';
import { TooltipProvider } from '../src/components/ui';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { MeetingSegment } from '../src/types/contract';

const SAMPLE_SEGMENT: MeetingSegment = {
  segment_id: 'seg_w13_1',
  meeting_id: 'm_w13',
  seq_num: 4,
  speaker_id: 'spk_1',
  speaker_name: '张工 · 架构师',
  speaker_color: '#14B8A6',
  start_ms: 60_000,
  end_ms: 75_000,
  raw_text: '灰度切流 10%，风控超时 200ms 怎么兜底？',
  utterance_ids: ['u_1'],
  is_merged: false,
  status: 'done',
  explanation: {
    segment_id: 'seg_w13_1',
    verbosity: 'standard',
    content_md: '测试内容',
    sections: {
      talk: '正在确认风控灰度切流 10% 时的超时兜底方案。',
      logic: '在交易成功率与风控拦截延迟之间做权衡。',
      relation: 'V2.1 规定超时 200ms 默认降级放行并异步告警。',
      questions: '异步审计告警延迟多久？',
    },
    citations: [
      {
        citation_index: 1,
        chunk_id: 'chk_32',
        doc_id: 'doc_v21',
        kb_id: 'default',
        doc_name: '订单风控需求_v2.1.docx',
        version: 'v2.1',
        heading_path: '§3.2 降级策略',
        snippet: '风控响应超 200ms 默认降级放行并异步写入审计告警队列。',
        score: 0.94,
      },
    ],
    model: 'qwen-plus',
    provider: 'qwen',
    used_fallback: false,
    is_mock: false,
    latency_ms: 420,
    feedback: 0,
  },
};

describe('Wave 13 Frontend Visual Refresh (M13-FE-001 ~ M13-FE-003)', () => {
  beforeEach(() => {
    useConnectionStore.setState({
      bridgeAvailable: true,
      connection: {
        state: 'ready',
        baseUrl: 'http://127.0.0.1:54321',
        wsUrl: 'ws://127.0.0.1:54321/api/v1/ws',
        token: 'test-token',
        version: '1.6.0',
        mode: 'managed',
        runtimeProfile: 'production',
        error: null,
      },
      appStatus: null,
      serverStatus: null,
      wsState: 'connected',
      heartbeatLatencyMs: 12,
      lastWsError: null,
    });

    const baseSettings = useSettingsStore.getState().settings;
    useSettingsStore.setState({
      settings: {
        ...baseSettings,
        asr: {
          ...baseSettings.asr,
          provider: 'volcengine',
          engine: 'seedasr_twopass',
          hotwords_enabled: true,
          has_credentials: true,
        },
        llm: {
          ...baseSettings.llm,
          primary_profile_id: 'qwen-plus',
          profiles: [
            {
              id: 'qwen-plus',
              name: '通义千问 Plus',
              provider: 'qwen',
              base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
              model: 'qwen-plus',
              has_api_key: true,
            },
          ],
        },
      },
    });

    useMeetingStore.setState({
      meetingId: 'm_w13',
      hydratedMeetingId: 'm_w13',
      meetingTitle: '风控引擎 V2.3 需求评审',
      meetingState: 'listening',
      elapsedMs: 1122_000,
      segments: [SAMPLE_SEGMENT],
      utterances: [],
      partialsByChannel: {},
      qas: [],
      bookmarkedSegmentIds: {},
    });
  });

  it('formats Volcengine Seed-ASR in BottomStatusBar in plain Chinese without raw engine codes', () => {
    render(<BottomStatusBar />);
    const summary = screen.getByTestId('bottom-model-summary');
    expect(summary).toHaveTextContent('豆包实时精修');
    expect(summary).toHaveTextContent('通义千问 Plus');
    expect(summary).toHaveTextContent('动态热词');
    expect(summary.textContent).not.toContain('volcengine');
    expect(summary.textContent).not.toContain('seedasr_twopass');
  });

  it('renders ExplainCardStream with Granola callout & clean Lucide section titles (zero emojis)', () => {
    render(
      <TooltipProvider>
        <ExplainCardStream
          segments={[SAMPLE_SEGMENT]}
          utterances={[]}
          verbosity="standard"
          explainingNow={false}
          regeneratingSegmentIds={{}}
          feedbackSubmittingIds={{}}
          canTriggerExplain
          onChangeVerbosity={() => undefined}
          onExplainNow={() => undefined}
          onRegenerate={() => undefined}
          onFeedback={() => undefined}
          onAskSegment={() => undefined}
          onClickCitation={() => undefined}
        />
      </TooltipProvider>,
    );

    const card = screen.getByTestId('segment-card-seg_w13_1');
    expect(card.className).toContain('mc-card-enter');
    expect(card).toHaveTextContent('通俗讲了啥');
    expect(card).toHaveTextContent('底层逻辑');
    expect(card).toHaveTextContent('和以往需求的关系');
    expect(card).toHaveTextContent('建议追问');
    expect(card.textContent).not.toMatch(/[🗣🧩📚❓📎]/u);
  });

  it('guides users to top control bar in TranscriptPanel empty state instead of removed Wave 6 dial', () => {
    render(
      <TooltipProvider>
        <TranscriptPanel
          utterances={[]}
          partialsByChannel={{}}
          asrStatus={{ loopback: 'idle', mic: 'idle' }}
          loadingHistory={false}
          renamingSpeakerId={null}
          canRenameSpeaker={false}
          onRenameSpeaker={async () => undefined}
        />
      </TooltipProvider>,
    );

    expect(screen.getByText(/开始实时记录/)).toBeInTheDocument();
    expect(screen.queryByText(/右下角快捷操作圆盘/)).not.toBeInTheDocument();
  });

  it('renders FloatingOverlayView with frosted glass HUD styling and clean citation sections', () => {
    render(<FloatingOverlayView />);
    const overlay = screen.getByTestId('floating-overlay-view');
    expect(overlay.className).toContain('mc-glass-hud');
    const seg = screen.getByTestId('floating-segment-seg_w13_1');
    expect(seg).toHaveTextContent('通俗讲了啥');
    expect(seg).toHaveTextContent('底层逻辑');
    expect(seg).toHaveTextContent('和以往需求的关系');
    expect(seg.textContent).not.toMatch(/[🗣🧩📚❓📎]/u);
  });
});
