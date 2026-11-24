import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  DIAL_CHILD_RADIUS,
  DIAL_DESKTOP_RADIUS,
  DIAL_EDGE_MARGIN,
  DIAL_MOBILE_RADIUS,
  DIAL_STORAGE_KEY,
  RADIAL_DIAL_ITEMS,
  computeDialItemPosition,
  computeDockedCenter,
  computeSafeExpandedCenter,
  getDialRadius,
  snapToNearestEdge,
} from '../src/components/meeting/MeetingActionDial';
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

describe('M6-UI-002 Phase 2 — Slim Top Bar, 3-Module Independent Fullscreen & 360° Radial Action Dial', () => {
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
    vi.restoreAllMocks();
  });

  // =========================================================================
  // 1. Pure Geometry & Anti-Clip Math for 360° Radial Dial (AC-3)
  // =========================================================================
  it('computes exact 5-item 360° radial coordinates (0/72/144/216/288°), responsive radius, edge snap & auto-inset safe center', () => {
    expect(RADIAL_DIAL_ITEMS).toHaveLength(5);
    expect(RADIAL_DIAL_ITEMS.map((i) => i.angleDeg)).toEqual([0, 72, 144, 216, 288]);
    expect(getDialRadius(1280)).toBe(DIAL_DESKTOP_RADIUS);
    expect(getDialRadius(640)).toBe(DIAL_MOBILE_RADIUS);

    // 0° = straight up (0, -R); 72° = upper-right; 144° = lower-right; 216° = lower-left; 288° = upper-left
    const p0 = computeDialItemPosition(0, 5, 88);
    expect(p0).toEqual({ angleDeg: 0, x: 0, y: -88 });

    const p1 = computeDialItemPosition(1, 5, 88);
    expect(p1.angleDeg).toBe(72);
    expect(p1.x).toBeCloseTo(88 * Math.sin((72 * Math.PI) / 180), 2);
    expect(p1.y).toBeCloseTo(-88 * Math.cos((72 * Math.PI) / 180), 2);

    const p2 = computeDialItemPosition(2, 5, 88);
    expect(p2.angleDeg).toBe(144);
    expect(p2.x).toBeGreaterThan(0);
    expect(p2.y).toBeGreaterThan(0);

    const p3 = computeDialItemPosition(3, 5, 88);
    expect(p3.angleDeg).toBe(216);
    expect(p3.x).toBeCloseTo(-p2.x, 2);
    expect(p3.y).toBeCloseTo(p2.y, 2);

    const p4 = computeDialItemPosition(4, 5, 88);
    expect(p4.angleDeg).toBe(288);
    expect(p4.x).toBeCloseTo(-p1.x, 2);
    expect(p4.y).toBeCloseTo(p1.y, 2);

    // Auto-inset pop-out: docked at far right edge of 1280x800 must shift inward to safeMargin = 88+DIAL_CHILD_RADIUS+16
    const rightDock = computeDockedCenter({ side: 'right', yRatio: 0.95 }, 1280, 800);
    expect(rightDock.x).toBe(1280 - DIAL_EDGE_MARGIN - 26); // 1238
    const safeRight = computeSafeExpandedCenter(rightDock, 1280, 800, 88);
    const expectedSafeMargin = 88 + DIAL_CHILD_RADIUS + DIAL_EDGE_MARGIN;
    expect(safeRight.safeMargin).toBe(expectedSafeMargin);
    expect(safeRight.x).toBe(1280 - expectedSafeMargin);
    expect(safeRight.y).toBe(800 - expectedSafeMargin);
    // Verify EVERY single orbital child button (+ caption clearance) stays strictly inside viewport [16, W-16] x [16, H-16]
    for (let i = 0; i < 5; i += 1) {
      const offset = computeDialItemPosition(i, 5, 88);
      const childX = safeRight.x + offset.x;
      const childY = safeRight.y + offset.y;
      expect(childX - DIAL_CHILD_RADIUS).toBeGreaterThanOrEqual(DIAL_EDGE_MARGIN);
      expect(childX + DIAL_CHILD_RADIUS).toBeLessThanOrEqual(1280 - DIAL_EDGE_MARGIN);
      expect(childY - DIAL_CHILD_RADIUS).toBeGreaterThanOrEqual(DIAL_EDGE_MARGIN);
      expect(childY + DIAL_CHILD_RADIUS).toBeLessThanOrEqual(800 - DIAL_EDGE_MARGIN);
    }

    // Edge snapping
    expect(snapToNearestEdge(120, 400, 1280, 800).side).toBe('left');
    expect(snapToNearestEdge(900, 400, 1280, 800).side).toBe('right');
  });

  // =========================================================================
  // 2. AC-1 Slim Single-Row Top Bar & Radix KB Popover + AC-4 Resizable Group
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

    // Top bar has timer, audio meter, title input, KB popover trigger — ZERO of the 5 dial control buttons!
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
  // 3. AC-3 Radial Dial Interactions, ARIA, Disabled Stop, Keyboard & Drag Snap
  // =========================================================================
  it('supports radial dial expand/collapse via trigger/backdrop/Esc, keeps stop disabled at 288° in idle, keyboard arrow cycling, and edge-snap persistence', () => {
    render(<MeetingPage />);

    const trigger = screen.getByTestId('meeting-action-dial-trigger');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(trigger).toHaveAttribute('aria-haspopup', 'menu');
    expect(trigger).toHaveAttribute('aria-label', '会议快捷操作圆盘');
    expect(screen.queryByTestId('meeting-action-dial-backdrop')).not.toBeInTheDocument();

    // Expand dial
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('meeting-action-dial-backdrop')).toBeInTheDocument();

    // Exactly 5 menuitems with angles 0, 72, 144, 216, 288
    const menuItems = screen.getAllByRole('menuitem');
    expect(menuItems).toHaveLength(5);
    expect(menuItems.map((el) => el.getAttribute('data-angle'))).toEqual([
      '0',
      '72',
      '144',
      '216',
      '288',
    ]);

    // In idle state, stop button stays at 288° and is disabled
    const stopBtn = screen.getByTestId('stop-listening-btn');
    expect(stopBtn).toHaveAttribute('data-angle', '288');
    expect(stopBtn).toBeDisabled();

    // Keyboard navigation: ArrowDown focuses first enabled item (0°), ArrowRight moves to 72° (mic), ArrowLeft wraps back
    const dial = screen.getByTestId('meeting-action-dial');
    fireEvent.keyDown(dial, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(screen.getByTestId('start-listening-btn'));

    fireEvent.keyDown(dial, { key: 'ArrowRight' });
    expect(document.activeElement).toBe(screen.getByTestId('toggle-mic-btn'));

    fireEvent.keyDown(dial, { key: 'ArrowLeft' });
    expect(document.activeElement).toBe(screen.getByTestId('start-listening-btn'));

    // Esc closes dial and returns focus to trigger
    fireEvent.keyDown(dial, { key: 'Escape' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(document.activeElement).toBe(trigger);

    // Clicking transparent backdrop closes dial
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(screen.getByTestId('meeting-action-dial-backdrop'));
    expect(trigger).toHaveAttribute('aria-expanded', 'false');

    // Drag >= 6px to left edge -> snaps to 'left' and persists ONLY non-sensitive mc.ui.dialPosition
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1200 });
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 800 });
    fireEvent(window, new Event('resize'));

    const dispatchPointer = (
      type: 'pointerdown' | 'pointermove' | 'pointerup',
      coords: { clientX: number; clientY: number; pointerId?: number; button?: number },
    ) => {
      const evt = new MouseEvent(type, {
        bubbles: true,
        cancelable: true,
        clientX: coords.clientX,
        clientY: coords.clientY,
        button: coords.button ?? 0,
      });
      Object.defineProperty(evt, 'pointerId', { value: coords.pointerId ?? 1 });
      Object.defineProperty(evt, 'pointerType', { value: 'mouse' });
      fireEvent(trigger, evt);
    };

    dispatchPointer('pointerdown', { pointerId: 1, button: 0, clientX: 1150, clientY: 600 });
    dispatchPointer('pointermove', { pointerId: 1, clientX: 120, clientY: 320 });
    dispatchPointer('pointerup', { pointerId: 1, clientX: 120, clientY: 320 });

    expect(dial).toHaveAttribute('data-dock-side', 'left');
    const savedRaw = localStorage.getItem(DIAL_STORAGE_KEY);
    expect(savedRaw).toBeTruthy();
    const saved = JSON.parse(savedRaw!);
    expect(saved.side).toBe('left');
    expect(typeof saved.yRatio).toBe('number');
    expect(Object.keys(saved).sort()).toEqual(['side', 'yRatio']);
  });

  // =========================================================================
  // 4. AC-2 Independent Fullscreen for ALL 3 Modules + Scroll Restore + Citation Sheet + Pinned Ask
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

    // Open dial first, then enter 'transcript' fullscreen -> dial auto-collapses & docks at fullscreen z-index
    const dialTrigger = screen.getByTestId('meeting-action-dial-trigger');
    fireEvent.click(dialTrigger);
    expect(dialTrigger).toHaveAttribute('aria-expanded', 'true');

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
    expect(dialTrigger).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('meeting-action-dial')).toHaveAttribute(
      'data-fullscreen-docked',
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

    // Opening dial inside fullscreen and pressing Esc closes ONLY dial, keeping context fullscreen open!
    fireEvent.click(dialTrigger);
    expect(dialTrigger).toHaveAttribute('aria-expanded', 'true');
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(dialTrigger).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('fullscreen-container-context')).toBeInTheDocument();

    // Second Esc exits context fullscreen
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('fullscreen-container-context')).not.toBeInTheDocument();
  });

  // =========================================================================
  // 5. Reviewer Regressions: M-1 (defaultPrevented Esc), M-3 (aria-hidden focus), Low #8 (pointercancel)
  // =========================================================================
  it('respects defaultPrevented on Escape in fullscreen (M-1), never traps focus inside aria-hidden dial menu (M-3), and recovers after pointercancel', () => {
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

    // M-3: Closing dial via menuitem click or backdrop MUST never leave activeElement inside aria-hidden="true" menu
    const trigger = screen.getByTestId('meeting-action-dial-trigger');
    const menu = screen.getByTestId('meeting-action-dial-menu');
    fireEvent.click(trigger);

    const micBtn = screen.getByTestId('toggle-mic-btn');
    act(() => {
      micBtn.focus();
    });
    expect(menu.contains(document.activeElement)).toBe(true);
    fireEvent.click(micBtn);
    expect(menu).toHaveAttribute('aria-hidden', 'true');
    expect(menu.contains(document.activeElement)).toBe(false);
    expect(document.activeElement).toBe(trigger);

    // Backdrop click also clears focus out of aria-hidden menu
    fireEvent.click(trigger);
    act(() => {
      micBtn.focus();
    });
    expect(menu.contains(document.activeElement)).toBe(true);
    fireEvent.click(screen.getByTestId('meeting-action-dial-backdrop'));
    expect(menu).toHaveAttribute('aria-hidden', 'true');
    expect(menu.contains(document.activeElement)).toBe(false);

    // Low #8: Cancelled pointer drag does not swallow subsequent click/keyboard activation
    const dispatchPointer = (
      type: 'pointerdown' | 'pointermove' | 'pointercancel',
      coords: { clientX: number; clientY: number },
    ) => {
      const evt = new MouseEvent(type, {
        bubbles: true,
        cancelable: true,
        clientX: coords.clientX,
        clientY: coords.clientY,
        button: 0,
      });
      Object.defineProperty(evt, 'pointerId', { value: 7 });
      Object.defineProperty(evt, 'pointerType', { value: 'mouse' });
      fireEvent(trigger, evt);
    };
    dispatchPointer('pointerdown', { clientX: 900, clientY: 500 });
    dispatchPointer('pointermove', { clientX: 850, clientY: 500 });
    dispatchPointer('pointercancel', { clientX: 850, clientY: 500 });

    // Next click opens dial immediately (not swallowed!)
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
  });
});
