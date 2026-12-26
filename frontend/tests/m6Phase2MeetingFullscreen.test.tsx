import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../src/App';
import type { OpenMainCitationPayload } from '../src/types/bridge';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { useThemeStore } from '../src/stores/themeStore';

function createSampleSegment() {
  return {
    segment_id: 'seg_fs_1',
    meeting_id: 'mtg_fs_1',
    seq_num: 1,
    speaker_id: 'spk_other',
    speaker_name: '产品-张三',
    speaker_color: '#3370FF',
    start_ms: 1000,
    end_ms: 4000,
    raw_text: '积分改为滚动12个月过期，老积分按迁移规则过渡。',
    utterance_ids: ['utt_fs_1'],
    is_merged: false,
    status: 'done' as const,
    explanation: {
      segment_id: 'seg_fs_1',
      verbosity: 'standard' as const,
      sections: {
        talk: '每笔积分满12个月独立过期。',
        logic: '- 独立记录获取与过期时间',
        relation: '相对V2自然年清零进行了调整 [#1]。',
        questions: '1. 老积分如何迁移？',
      },
      content_md: '### 🗣 他在说什么',
      citations: [
        {
          citation_index: 1,
          chunk_id: 'chk_fs_expire',
          doc_id: 'doc_fs_v2',
          kb_id: 'default',
          doc_name: '会员积分PRD-V2.md',
          version: 'V2.0',
          heading_path: '3.2 过期规则',
          snippet: 'V2 原先按自然年清零。',
          score: 0.91,
        },
      ],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: false,
      latency_ms: 28,
      feedback: 0 as const,
      error_message: null,
    },
  };
}

function createSamplePreview() {
  return {
    document: {
      id: 'doc_fs_v2',
      kb_id: 'default',
      filename: '会员积分PRD-V2.md',
      version: 'V2.0',
      file_ext: '.md',
      file_size: 1024,
      status: 'ready' as const,
      error_message: '',
      chunk_count: 1,
      enabled: true,
      created_at: '2026-11-23T00:00:00Z',
      updated_at: '2026-11-23T00:00:00Z',
    },
    content_md: '## 3.2 过期规则\nV2 原先按自然年清零。',
    chunks: [
      {
        id: 'chk_fs_expire',
        chunk_index: 0,
        heading_path: '3.2 过期规则',
        content: 'V2 原先按**自然年清零**。',
        char_count: 14,
      },
    ],
  };
}

describe('M6-UI-002 Phase 2 — Slim Top Bar & 3-Module Independent Fullscreen', () => {
  const originalRaf = window.requestAnimationFrame;

  beforeEach(() => {
    localStorage.clear();
    useThemeStore.getState().reset();
    useSettingsStore.getState().reset();
    useKbStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      serverStatus: {
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        audio_levels: { loopback: 0, mic: 0 },
        error: null,
      },
      heartbeatLatencyMs: 10,
      lastWsError: null,
      eventLog: [],
      apiClient: null,
      sendControl: vi.fn(),
    });
    // Synchronous rAF for deterministic scroll restoration & focus assertions
    window.requestAnimationFrame = ((cb: FrameRequestCallback) => {
      cb(0);
      return 1;
    }) as typeof window.requestAnimationFrame;
  });

  afterEach(() => {
    window.requestAnimationFrame = originalRaf;
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  // =========================================================================
  // 1. AC-1 Slim Single-Row Top Bar & Radix KB Popover + AC-4 Resizable Group
  // =========================================================================
  it('keeps Meeting top bar slim without the 5 moved control buttons, renders resizable split panes, and manages KB multi-selection via Popover', async () => {
    const mockApiClient = {
      getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
      listKnowledgeBases: vi.fn(async () => ({
        items: [
          {
            id: 'kb_core',
            name: '核心业务PRD库',
            description: '',
            enabled: true,
            doc_count: 5,
            chunk_count: 20,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '',
            updated_at: '',
          },
          {
            id: 'kb_pay',
            name: '支付结算库',
            description: '',
            enabled: true,
            doc_count: 3,
            chunk_count: 11,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '',
            updated_at: '',
          },
        ],
        active_embedding: { provider: 'mock', model: 'mock-embed', is_mock: true },
      })),
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApiClient });

    render(<MeetingPage />);
    // Only a new idle session initializes the default book. Check it before switching to live.
    await waitFor(() => {
      expect(screen.getByTestId('meeting-kb-selector')).toHaveTextContent('知识库 (1)');
    });
    act(() => { useMeetingStore.setState({ meetingState: 'listening' }); });

    // The active bar keeps the selected book and adds the live meters.
    const topBar = screen.getByTestId('meeting-top-bar');
    expect(within(topBar).getByTestId('meeting-timer')).toBeInTheDocument();
    expect(within(topBar).getByTestId('dual-audio-level-meter')).toBeInTheDocument();
    expect(within(topBar).getByTestId('meeting-kb-selector')).toBeInTheDocument();
    expect(within(topBar).queryByTestId('start-listening-btn')).not.toBeInTheDocument();
    expect(within(topBar).queryByTestId('toggle-mic-btn')).not.toBeInTheDocument();
    expect(within(topBar).queryByTestId('toggle-floating-window-btn')).not.toBeInTheDocument();
    expect(within(topBar).queryByTestId('open-replay-modal-btn')).not.toBeInTheDocument();
    expect(within(topBar).queryByTestId('stop-listening-btn')).not.toBeInTheDocument();

    // Desktop resizable split panes + handles are present
    expect(screen.getByTestId('meeting-resizable-group')).toBeInTheDocument();
    expect(screen.getByTestId('resize-handle-transcript-explain')).toBeInTheDocument();
    expect(screen.getByTestId('resize-handle-explain-context')).toBeInTheDocument();

    // KB Popover opens: Wave 7 first-install defaults to 'default' (1), toggling kb_pay -> 2, clearing -> all enabled (2)
    await waitFor(() => {
      expect(screen.getByTestId('meeting-kb-selector')).toHaveTextContent('知识库 (1)');
    });
    fireEvent.click(screen.getByTestId('meeting-kb-selector'));
    const popover = await screen.findByTestId('meeting-kb-popover');
    const optPay = within(popover).getByTestId('meeting-kb-option-kb_pay');
    fireEvent.click(optPay);
    expect(optPay).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('meeting-kb-selector')).toHaveTextContent('知识库 (2)');

    fireEvent.click(within(popover).getByTestId('meeting-kb-clear-btn'));
    expect(screen.getByTestId('meeting-kb-selector')).toHaveTextContent('知识库 (2)');
  });

  // =========================================================================
  // 2. Wave 8 P0: 360° Dial Replaced by Fixed Top Meeting Control Bar
  // =========================================================================
  it('renders fixed top-bar controls directly without 360° floating dial (Wave 8 P0)', () => {
    render(<MeetingPage />);

    expect(screen.queryByTestId('meeting-action-dial')).not.toBeInTheDocument();
    expect(screen.getByTestId('meeting-top-bar')).toBeInTheDocument();
    expect(screen.getByTestId('meeting-start-btn')).toHaveTextContent('开始实时记录');
    expect(screen.getByTestId('meeting-start-more-btn')).toBeInTheDocument();
    expect(screen.getByTestId('meeting-mic-toggle-btn')).toBeInTheDocument();
    expect(screen.getByTestId('meeting-floating-btn')).toBeInTheDocument();
  });

  // =========================================================================
  // 3. AC-2 Independent Fullscreen for ALL 3 Modules + Scroll Restore + Citation Sheet + Pinned Ask
  // =========================================================================
  it('supports independent fullscreen for transcript, explain (with citation Sheet & layered Esc), and context (with pinned Ask bar), preserving scrollTop and handling WS offline', async () => {
    const getDocumentDetailSpy = vi.fn(async () => createSamplePreview());
    const askSpy = vi.fn(async () => ({
      ask_id: 'ask_fs_1',
      meeting_id: 'mtg_fs_1',
      question: '举个例子',
      status: 'streaming' as const,
      is_mock: true,
    }));

    const mockApiClient = {
      getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
      getDocumentDetail: getDocumentDetailSpy,
      askMeetingQuestion: askSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApiClient });
    useMeetingStore.setState({
      meetingId: 'mtg_fs_1',
      hydratedMeetingId: 'mtg_fs_1',
      meetingState: 'listening',
      utterances: [
        {
          utterance_id: 'utt_fs_1',
          meeting_id: 'mtg_fs_1',
          speaker_id: 'spk_other',
          speaker_name: '产品-张三',
          speaker_color: '#3370FF',
          channel: 'loopback',
          text: '积分改为滚动12个月过期。',
          start_ms: 1000,
          end_ms: 4000,
          is_mock: true,
        },
      ],
      segments: [createSampleSegment()],
    });

    render(<MeetingPage />);

    // Pre-set scrollTop on transcript container to verify scrollTop restoration after fullscreen exit
    const transcriptScroller = screen.getByTestId('transcript-scroll-container');
    Object.defineProperty(transcriptScroller, 'scrollTop', {
      configurable: true,
      writable: true,
      value: 240,
    });

    // Enter 'transcript' fullscreen cleanly
    fireEvent.click(screen.getByTestId('fullscreen-btn-transcript'));
    expect(screen.getByTestId('fullscreen-container-transcript')).toHaveAttribute(
      'data-fullscreen',
      'true',
    );
    expect(screen.getByTestId('meeting-module-explain')).toHaveAttribute(
      'data-hidden-by-fullscreen',
      'true',
    );
    expect(screen.getByTestId('meeting-module-context')).toHaveAttribute(
      'data-hidden-by-fullscreen',
      'true',
    );

    // Simulate WS disconnect while in transcript fullscreen -> shows subtle offline banner without kicking out
    act(() => {
      useConnectionStore.setState({ wsState: 'disconnected' });
    });
    expect(screen.getByTestId('fullscreen-ws-offline-banner')).toBeInTheDocument();
    expect(screen.getByTestId('fullscreen-container-transcript')).toBeInTheDocument();

    // Restore WS, mutate scrollTop while fullscreen, then exit -> restores cached scrollTop (240)
    act(() => {
      useConnectionStore.setState({ wsState: 'connected' });
    });
    transcriptScroller.scrollTop = 10;
    fireEvent.click(screen.getByTestId('exit-fullscreen-btn'));
    expect(screen.queryByTestId('fullscreen-container-transcript')).not.toBeInTheDocument();
    expect(transcriptScroller.scrollTop).toBe(240);

    // --- Module 2: 'explain' fullscreen + Citation Sheet + Layered Esc ---
    fireEvent.click(screen.getByTestId('fullscreen-btn-explain'));
    expect(screen.getByTestId('fullscreen-container-explain')).toBeInTheDocument();
    expect(screen.getByTestId('explain-verbosity-switcher')).toBeInTheDocument();
    expect(screen.getByTestId('explain-now-btn')).toBeInTheDocument();

    // Click citation capsule -> opens Radix Sheet right drawer WITHOUT exiting explain fullscreen
    fireEvent.click(screen.getByTestId('citation-capsule-seg_fs_1-chk_fs_expire'));
    await waitFor(() => {
      expect(getDocumentDetailSpy).toHaveBeenCalledWith('doc_fs_v2');
    });
    const sheet = await screen.findByTestId('fullscreen-citation-sheet');
    expect(sheet).toBeInTheDocument();
    expect(within(sheet).getByTestId('sheet-preview-doc-name')).toHaveTextContent(
      '会员积分PRD-V2.md',
    );
    expect(screen.getByTestId('fullscreen-container-explain')).toBeInTheDocument();

    // Layered Esc #1: closes Citation Sheet ONLY, keeping explain fullscreen active!
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => {
      expect(screen.queryByTestId('fullscreen-citation-sheet')).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('fullscreen-container-explain')).toBeInTheDocument();

    // Layered Esc #2: exits explain fullscreen cleanly!
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('fullscreen-container-explain')).not.toBeInTheDocument();

    // --- Module 3: 'context' fullscreen + pinned Ask footer ---
    fireEvent.click(screen.getByTestId('fullscreen-btn-context'));
    const contextFs = screen.getByTestId('fullscreen-container-context');
    expect(contextFs).toBeInTheDocument();
    const pinnedFooter = within(contextFs).getByTestId('context-fullscreen-ask-footer');
    expect(pinnedFooter).toBeInTheDocument();

    // Submit follow-up quick question directly from pinned Ask footer inside context fullscreen
    fireEvent.click(within(pinnedFooter).getByTestId('quick-ask-capsule-0'));
    await waitFor(() => {
      expect(askSpy).toHaveBeenCalledWith('mtg_fs_1', {
        question: '举个例子',
        selected_text: undefined,
        segment_id: undefined,
      });
    });

    // Esc exits context fullscreen
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('fullscreen-container-context')).not.toBeInTheDocument();
  });

  it.each(['compact', 'explain', 'transcript'] as const)(
    'opens verified overlay citations in %s, ignores late completion after dismiss and accepts a repeat',
    async (layout) => {
      vi.stubGlobal('matchMedia', (media: string) => ({
        matches: layout === 'compact' && media.includes('max-width'),
        media, addEventListener: vi.fn(), removeEventListener: vi.fn(),
      }));
      let receive!: (payload: OpenMainCitationPayload) => void;
      vi.stubGlobal('copilotBridge', {
        onOpenCitationEvent(callback: typeof receive) {
          receive = callback;
          return () => {};
        },
      });
      const seg = createSampleSegment();
      const message = {
        ...seg.explanation.citations[0], meeting_id: seg.meeting_id, segment_id: seg.segment_id,
      };
      let finish!: (value: ReturnType<typeof createSamplePreview>) => void;
      const slow = new Promise<ReturnType<typeof createSamplePreview>>(resolve => { finish = resolve; });
      const getDocumentDetail = vi.fn(async () => createSamplePreview()).mockReturnValueOnce(slow);
      useMeetingStore.setState({
        meetingId: seg.meeting_id, activeMeetingId: seg.meeting_id, hydratedMeetingId: seg.meeting_id,
        meetingState: 'listening', segments: [seg],
      });
      const { initialize } = useConnectionStore.getState();
      useConnectionStore.setState({
        initialize: vi.fn(async () => undefined),
        apiClient: { getDocumentDetail } as unknown as LocalCoreApiClient,
      });
      const drawer = layout === 'compact' ? 'compact-context-drawer' : 'fullscreen-citation-sheet';
      const panel = layout === 'compact' ? 'right' : 'sheet';
      const app = render(<App />);
      try {
        if (layout !== 'compact') fireEvent.click(screen.getByTestId('fullscreen-btn-' + layout));
        act(() => receive(message));
        expect(await screen.findByTestId(drawer)).toBeVisible();
        fireEvent.keyDown(document, { key: 'Escape' });
        await waitFor(() => expect(screen.queryByTestId(drawer)).toBeNull());
        await act(async () => { finish(createSamplePreview()); await slow; });
        expect(screen.queryByTestId(drawer)).toBeNull();
        act(() => receive(message));
        const reopened = await screen.findByTestId(drawer);
        expect(await within(reopened).findByTestId(panel + '-preview-doc-name')).toHaveTextContent(message.doc_name);
        if (layout !== 'compact') expect(screen.getByTestId('fullscreen-container-' + layout)).toBeInTheDocument();
        act(() => receive({ ...message, meeting_id: 'different' }));
        expect(within(reopened).getByText(/无法确定原出处版本或归属/)).toBeVisible();
        expect(screen.queryByTestId(panel + '-preview-doc-name')).toBeNull();
        expect(getDocumentDetail).toHaveBeenCalledTimes(2);
      } finally {
        app.unmount();
        useConnectionStore.setState({ initialize });
      }
    },
  );

  it('opens the narrow drawer for a linked question without sending the original card as selected text', async () => {
    vi.stubGlobal('matchMedia', (media: string) => ({
      matches: media.includes('max-width'), media, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    }));
    const seg = createSampleSegment();
    const ask = vi.fn(async () => ({
      ask_id: 'qa', meeting_id: seg.meeting_id, question: '旧规则？', status: 'streaming', is_mock: true,
    }));
    useConnectionStore.setState({ apiClient: { askMeetingQuestion: ask } as unknown as LocalCoreApiClient });
    useMeetingStore.setState({
      meetingId: seg.meeting_id, hydratedMeetingId: seg.meeting_id, meetingState: 'listening', segments: [seg],
    });
    useMeetingStore.getState().setAskContext({ selectedText: '上次选文' });
    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('ask-segment-' + seg.segment_id));
    const drawer = await screen.findByTestId('compact-context-drawer');
    expect(drawer).toHaveTextContent(seg.raw_text);
    const input = within(drawer).getByTestId('bottom-ask-input');
    fireEvent.change(input, { target: { value: '旧规则？' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(ask).toHaveBeenCalledWith(seg.meeting_id, {
      question: '旧规则？', segment_id: seg.segment_id,
    }));
  });

  it('keeps the draft when leaving the narrow-window drawer for the three-column layout', async () => {
    let narrow = true;
    vi.stubGlobal('matchMedia', (media: string) => ({
      matches: narrow && media.includes('max-width'),
      media,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    useMeetingStore.setState({ meetingState: 'listening' });
    render(<MeetingPage />);
    expect(screen.getByTestId('meeting-module-transcript')).toBeVisible();
    expect(screen.getByTestId('meeting-module-explain')).toBeVisible();
    expect(screen.queryByTestId('meeting-module-context')).toBeNull();

    fireEvent.click(screen.getByTestId('open-compact-context'));
    const drawer = await screen.findByTestId('compact-context-drawer');
    fireEvent.change(within(drawer).getByTestId('bottom-ask-input'), {
      target: { value: '确认一下灰度范围' },
    });
    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByTestId('compact-context-drawer')).toBeNull());
    narrow = false;
    fireEvent.resize(window);
    expect(screen.queryByTestId('open-compact-context')).toBeNull();
    expect(screen.getByTestId('bottom-ask-input')).toHaveValue('确认一下灰度范围');
  });

  // =========================================================================
  // 4. Reviewer Regressions: M-1 (defaultPrevented Esc)
  // =========================================================================
  it('respects defaultPrevented on Escape in fullscreen (M-1)', () => {
    useMeetingStore.setState({ meetingState: 'listening' });
    render(<MeetingPage />);

    // M-1: Enter transcript fullscreen, then fire an Escape event already consumed by a higher layer (e.g. CommandPalette)
    fireEvent.click(screen.getByTestId('fullscreen-btn-transcript'));
    expect(screen.getByTestId('fullscreen-container-transcript')).toBeInTheDocument();

    const consumedEsc = new KeyboardEvent('keydown', {
      key: 'Escape',
      bubbles: true,
      cancelable: true,
    });
    consumedEsc.preventDefault();
    window.dispatchEvent(consumedEsc);
    // Must remain in fullscreen because Escape was already consumed!
    expect(screen.getByTestId('fullscreen-container-transcript')).toBeInTheDocument();

    // Unconsumed Escape exits fullscreen cleanly
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('fullscreen-container-transcript')).not.toBeInTheDocument();
  });
});
