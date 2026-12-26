// @vitest-environment jsdom
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { GlobalShortcutsCard } from '../src/components/settings/GlobalShortcutsCard';
import { TopStatusBar } from '../src/components/TopStatusBar';
import { TooltipProvider } from '../src/components/ui';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import type { CopilotBridgeApi } from '../src/types/bridge';
import type { MeetingSegment } from '../src/types/contract';

function makeSegment(id: string, seqNum: number, talk: string): MeetingSegment {
  return {
    segment_id: id,
    meeting_id: 'mtg_w8',
    seq_num: seqNum,
    speaker_id: 'spk_other',
    speaker_name: '产品-李四',
    speaker_color: '#3370FF',
    start_ms: seqNum * 10000,
    end_ms: seqNum * 10000 + 4000,
    raw_text: `原话 ${seqNum}`,
    utterance_ids: [`utt_${seqNum}`],
    is_merged: false,
    status: 'done',
    explanation: {
      segment_id: id,
      verbosity: 'standard',
      sections: {
        talk,
        logic: '业务逻辑拆解',
        relation: '对比 V2 存在规则修改',
        questions: '1. 存量如何迁移？',
      },
      content_md: talk,
      citations: [
        {
          citation_index: 1,
          chunk_id: `chk_${seqNum}`,
          doc_id: 'doc_prd_v2',
          kb_id: 'default',
          doc_name: '积分体系PRD.md',
          version: 'V2.0',
          heading_path: '3.2 过期策略',
          snippet: 'V2 规定积分按自然年清零，不滚动延续。',
          score: 0.91,
        },
      ],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: false,
      latency_ms: 42,
      feedback: 0,
      error_message: null,
    },
  };
}

describe('Wave 8 P0 UX Redesign (M8-FE-002 / M8-FE-004 / M8-FE-005)', () => {
  beforeEach(() => {
    window.localStorage.clear();
    delete window.copilotBridge;
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      wsState: 'connected',
      sendControl: vi.fn(),
      apiClient: null,
    });
  });

  it('M8-FE-002: shows cross-page recording pill in TopStatusBar on non-meeting tabs and navigates back', () => {
    const onSelectTab = vi.fn();
    useMeetingStore.setState({
      meetingState: 'listening',
      elapsedMs: 65_000,
      lastStatusAtMs: Date.now(),
    });

    const { rerender } = render(
      <TooltipProvider>
        <TopStatusBar activeTab="meeting" onSelectTab={onSelectTab} />
      </TooltipProvider>,
    );
    // On meeting tab: no duplicate cross-page pill
    expect(screen.queryByTestId('global-recording-pill')).toBeNull();

    // On knowledge tab: red recording pill visible & jumps back to meeting
    rerender(
      <TooltipProvider>
        <TopStatusBar activeTab="knowledge" onSelectTab={onSelectTab} />
      </TooltipProvider>,
    );
    const pill = screen.getByTestId('global-recording-pill');
    expect(pill).toHaveTextContent('录音中');
    expect(pill).toHaveTextContent('返回会议');
    fireEvent.click(pill);
    expect(onSelectTab).toHaveBeenCalledWith('meeting');
  });

  it('M8-FE-004: FloatingOverlayView supports screen-share shield, history paging + unseen jump, bookmark, inline citation preview, quick ask, and collapse capsule', async () => {
    const setFloatingOpts = vi.fn().mockResolvedValue({
      open: true,
      opacity: 0.92,
      alwaysOnTop: true,
      contentProtection: false,
      collapsed: false,
    });
    const openMainCitation = vi.fn().mockResolvedValue(undefined);
    const askSpy = vi.fn().mockResolvedValue({
      ask_id: 'ask_float_1',
      meeting_id: 'mtg_w8',
      question: '退款积分怎么算？',
      status: 'streaming',
      is_mock: true,
    });

    window.copilotBridge = {
      setFloatingWindowOptions: setFloatingOpts,
      openMainCitation,
    } as unknown as CopilotBridgeApi;

    useConnectionStore.setState({
      apiClient: {
        askMeetingQuestion: askSpy,
      } as unknown as LocalCoreApiClient,
    });

    useMeetingStore.setState({
      meetingId: 'mtg_w8',
      hydratedMeetingId: 'mtg_w8',
      meetingState: 'listening',
      segments: [
        makeSegment('seg_1', 1, '第一段大白话'),
        makeSegment('seg_2', 2, '第二段大白话'),
      ],
    });

    render(<FloatingOverlayView />);

    // 1. Default screen-share protection shield is ON and toggleable
    const shieldBtn = screen.getByTestId('floating-content-protection-btn');
    expect(shieldBtn).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(shieldBtn);
    expect(setFloatingOpts).toHaveBeenCalledWith({ contentProtection: false });

    // 2. Switch to single-card mode and page backward to card 1/2
    fireEvent.click(screen.getByTestId('floating-options-btn'));
    expect(screen.getByTestId('floating-layout-single')).toBeVisible();
    fireEvent.click(screen.getByTestId('floating-layout-single'));
    fireEvent.click(screen.getByTestId('floating-options-btn'));
    expect(screen.getByTestId('floating-single-card-indicator')).toHaveTextContent('第 2 / 2 段');
    fireEvent.click(screen.getByTestId('floating-prev-card-btn'));
    expect(screen.getByTestId('floating-single-card-indicator')).toHaveTextContent('第 1 / 2 段');
    expect(screen.getByTestId('floating-jump-latest-btn')).toHaveTextContent('+1新 · 回最新');

    // Jump back to latest
    fireEvent.click(screen.getByTestId('floating-jump-latest-btn'));
    expect(screen.getByTestId('floating-single-card-indicator')).toHaveTextContent('第 2 / 2 段');

    // 3. Bookmark toggle persists in store
    const bookmarkBtn = screen.getByTestId('floating-bookmark-seg_2');
    fireEvent.click(bookmarkBtn);
    expect(useMeetingStore.getState().bookmarkedSegmentIds.seg_2).toBe(true);

    // 4. Click citation capsule expands inline 4-line preview without opening main window; clicking "在主窗看全文" calls IPC
    fireEvent.click(screen.getByTestId('floating-citation-seg_2-chk_2'));
    expect(screen.getByTestId('floating-citation-inline-chk_2')).toHaveTextContent(
      'V2 规定积分按自然年清零',
    );
    expect(openMainCitation).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('floating-open-main-citation-chk_2'));
    expect(openMainCitation).toHaveBeenCalledWith({
      doc_id: 'doc_prd_v2',
      chunk_id: 'chk_2', meeting_id: 'mtg_w8', segment_id: 'seg_2', kb_id: 'default', version: 'V2.0',
    });

    // 5. Quick-ask bottom bar opens slide-up drawer & submits question
    const quickInput = screen.getByTestId('floating-quick-ask-input');
    fireEvent.focus(quickInput);
    expect(screen.getByTestId('floating-ask-drawer')).toBeInTheDocument();
    fireEvent.change(quickInput, { target: { value: '退款积分怎么算？' } });
    fireEvent.keyDown(quickInput, { key: 'Enter', isComposing: true });
    fireEvent.keyDown(quickInput, { key: 'Escape', isComposing: true });
    expect(askSpy).not.toHaveBeenCalled();
    expect(screen.getByTestId('floating-ask-drawer')).toBeVisible();
    fireEvent.click(screen.getByTestId('floating-quick-ask-submit-btn'));
    await waitFor(() => {
      expect(askSpy).toHaveBeenCalledWith('mtg_w8', {
        question: '退款积分怎么算？',
      });
    });

    // 6. Collapse to compact 260x44 capsule & expand back
    fireEvent.click(screen.getByTestId('floating-collapse-btn'));
    expect(screen.getByTestId('floating-collapsed-capsule')).toBeInTheDocument();
    expect(setFloatingOpts).toHaveBeenCalledWith({ collapsed: true });
    fireEvent.click(screen.getByTestId('floating-expand-btn'));
    expect(screen.getByTestId('floating-overlay-view')).toBeInTheDocument();
  });

  it('M8-FE-005: GlobalShortcutsCard displays OS conflict badge and supports custom recording & reset', async () => {
    const getGlobalShortcuts = vi.fn().mockResolvedValue([
      {
        id: 'toggle_floating',
        label: '显示 / 隐藏悬浮窗',
        accelerator: 'Alt+Shift+M',
        registered: true,
        conflict: false,
      },
      {
        id: 'boss_hide',
        label: '老板键（瞬间隐藏全部窗口）',
        accelerator: 'Alt+Shift+H',
        registered: false,
        conflict: true,
      },
    ]);
    const setGlobalShortcuts = vi.fn().mockResolvedValue([
      {
        id: 'toggle_floating',
        label: '显示 / 隐藏悬浮窗',
        accelerator: 'Alt+Shift+K',
        registered: true,
        conflict: false,
      },
      {
        id: 'boss_hide',
        label: '老板键（瞬间隐藏全部窗口）',
        accelerator: 'Alt+Shift+H',
        registered: false,
        conflict: true,
      },
    ]);
    const resetGlobalShortcuts = vi.fn().mockResolvedValue([
      {
        id: 'toggle_floating',
        label: '显示 / 隐藏悬浮窗',
        accelerator: 'Alt+Shift+M',
        registered: true,
        conflict: false,
      },
    ]);

    window.copilotBridge = {
      getGlobalShortcuts,
      setGlobalShortcuts,
      resetGlobalShortcuts,
    } as unknown as CopilotBridgeApi;

    render(<GlobalShortcutsCard />);

    expect(await screen.findByTestId('shortcut-conflict-boss_hide')).toHaveTextContent('冲突');

    // Record custom shortcut Alt+Shift+K
    fireEvent.click(screen.getByTestId('record-shortcut-toggle_floating'));
    act(() => {
      window.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'k', altKey: true, shiftKey: true, bubbles: true }),
      );
    });
    await waitFor(() => {
      expect(setGlobalShortcuts).toHaveBeenCalledWith({ toggle_floating: 'Alt+Shift+K' });
    });

    // Reset to defaults
    fireEvent.click(screen.getByTestId('reset-global-shortcuts-btn'));
    await waitFor(() => {
      expect(resetGlobalShortcuts).toHaveBeenCalledTimes(1);
    });
  });
});
