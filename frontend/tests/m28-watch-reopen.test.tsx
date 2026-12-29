/**
 * Wave 28 round-3 regression tests:
 * 1. FloatingOverlayView same-meeting hide -> reopen clears old snapshot, re-joins,
 *    receives fresh snapshot, new intent succeeds, and old link remains `stale`.
 * 2. Meeting switch rejects old snapshot and clears floating overlay.
 * 3. TrackingPanel `focusTopicRequest` overrides active filter to `all`, highlights & focuses target topic.
 */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { TrackingPanel } from '../src/agent/TrackingPanel';
import { useWatchStore } from '../src/agent/watchStore';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { WatchRelayHost } from '../electron/watchRelay';

vi.mock('../src/agent/registry', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/agent/registry')>()),
  isW28WatchRelayEnabled: () => true,
  isW28BuildEnabled: () => true,
}));

const DIST = 'file:///app/dist/index.html';

function makeWindow(url: string) {
  const sent: Array<Record<string, unknown>> = [];
  const listeners = new Set<(arg: Record<string, unknown>) => void>();
  return {
    visible: true,
    sent,
    listeners,
    isVisible() {
      return this.visible;
    },
    isDestroyed() {
      return false;
    },
    webContents: {
      mainFrame: { url },
      getURL: () => url,
      send(_name: string, arg: Record<string, unknown>) {
        sent.push(arg);
        for (const fn of listeners) fn(arg);
      },
    },
  };
}

describe('M28 round-3 floating reopen & open_topic focus regressions', () => {
  it('clears on hide, re-joins with new link on reopen, rejects old link, and handles meeting switch', async () => {
    const main = makeWindow(DIST);
    const floating = makeWindow(`${DIST}?window=floating`);
    const relay = new WatchRelayHost({
      getMainWindow: () => main as never,
      getFloatingWindow: () => floating as never,
      distIndexUrl: DIST,
    });
    const me = { sender: main.webContents, senderFrame: main.webContents.mainFrame };
    const fe = { sender: floating.webContents, senderFrame: floating.webContents.mainFrame };
    const meetingId = 'mtg_reopen_1';
    const bind1 = relay.bind(me as never, { meetingId, watchId: '1'.repeat(32) });
    if (!bind1.ok) throw new Error('bind failed');

    const join = vi.fn(async (input: unknown) => relay.join(fe as never, input));
    const history: Array<{ ok: boolean; code?: string }> = [];
    window.copilotBridge = {
      watch: {
        join,
        bind: vi.fn(),
        publish: vi.fn(),
        clear: async (input: unknown) => relay.clear(fe as never, input),
        sendIntent: async (input: unknown) => {
          const res = relay.sendIntent(fe as never, input);
          history.push(res as { ok: boolean; code?: string });
          return res;
        },
        onEvent: (fn: (ev: Record<string, unknown>) => void) => {
          floating.listeners.add(fn);
          return () => floating.listeners.delete(fn);
        },
      },
    } as never;

    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({ bridgeAvailable: true, wsState: 'connected', apiClient: null });
    useMeetingStore.setState({
      meetingId,
      hydratedMeetingId: meetingId,
      meetingState: 'listening',
      sourceMode: 'live',
    });

    const view = render(<FloatingOverlayView />);
    await waitFor(() => expect(join).toHaveBeenCalledTimes(1));
    const oldLink = String(main.sent.find((x) => x.type === 'ready')?.link ?? '');
    expect(oldLink).toMatch(/^[a-f0-9]{32}$/);

    act(() => {
      const pub = relay.publish(me as never, {
        binding: bind1.value.binding,
        link: oldLink,
        revision: 1,
        items: [{ topicId: '2'.repeat(32), question: 'Old snapshot', state: 'review' }],
      });
      expect(pub.ok).toBe(true);
    });
    const strip = () => screen.queryByTestId('floating-w28-watch-strip');
    await waitFor(() => expect(strip()?.textContent).toContain('Old snapshot'));
    fireEvent.click(strip()!.querySelector('button')!);
    expect(history[0]?.ok).toBe(true);

    // Hide floating window -> cleared immediately, detached sent to main.
    await act(async () => {
      floating.visible = false;
      relay.invalidateFloating();
      Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
      window.dispatchEvent(new Event('blur'));
    });
    expect(main.sent.some((x) => x.type === 'detached' && x.link === oldLink)).toBe(true);
    await waitFor(() => expect(strip()).toBeNull());

    // Reopen same meeting -> automatically re-joins with new link and receives fresh snapshot.
    await act(async () => {
      floating.visible = true;
      Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
      window.dispatchEvent(new Event('focus'));
    });
    await waitFor(() => expect(join.mock.calls.length).toBeGreaterThanOrEqual(2));
    const readyEvents = main.sent.filter((x) => x.type === 'ready');
    const newLink = String(readyEvents[readyEvents.length - 1]?.link ?? '');
    expect(newLink).not.toBe(oldLink);

    // Old link stays stale after reopen.
    const staleRes = relay.sendIntent(fe as never, {
      link: oldLink,
      revision: 1,
      requestId: 'a'.repeat(32),
      action: 'open_topic',
      target: '2'.repeat(32),
    });
    expect(staleRes.ok).toBe(false);
    if (!staleRes.ok) expect(staleRes.code).toBe('stale');

    act(() => {
      const pub2 = relay.publish(me as never, {
        binding: bind1.value.binding,
        link: newLink,
        revision: 1,
        items: [{ topicId: '3'.repeat(32), question: 'Fresh snapshot', state: 'clear' }],
      });
      expect(pub2.ok).toBe(true);
    });
    await waitFor(() => expect(strip()?.textContent).toContain('Fresh snapshot'));
    fireEvent.click(strip()!.querySelector('button')!);
    expect(history[history.length - 1]?.ok).toBe(true);

    // Switching meeting clears overlay and rejects stale snapshots on the old link.
    await act(async () => {
      useMeetingStore.setState({
        meetingId: 'mtg_reopen_2',
        hydratedMeetingId: 'mtg_reopen_2',
      });
    });
    await waitFor(() => expect(strip()).toBeNull());
    const afterSwitchPub = relay.publish(me as never, {
      binding: bind1.value.binding,
      link: newLink,
      revision: 2,
      items: [{ topicId: '4'.repeat(32), question: 'Wrong meeting', state: 'review' }],
    });
    expect(afterSwitchPub.ok).toBe(false);
    view.unmount();
  });

  it('TrackingPanel clears excluding filter, highlights and focuses requested topicId', async () => {
    useWatchStore.getState().resetAll();
    useWatchStore.getState().armTopics({
      topics: [
        { question: '议题 A：付款时限？', sourceKind: 'prepared' },
        { question: '议题 B：库存释放顺序？', sourceKind: 'typed' },
      ],
      includeSelf: false,
      nowMs: 1000,
    });
    useWatchStore.getState().noteControlStart({
      connectionGeneration: 1,
      idleMeetingEpoch: 0,
      nowMs: 1100,
    });
    useWatchStore.getState().bindFromStatus({
      statusState: 'listening',
      meetingId: 'mtg_focus_1',
      sourceMode: 'live',
      isMock: false,
      activeMeetingId: 'mtg_focus_1',
      storeMeetingId: 'mtg_focus_1',
      meetingEpoch: 1,
      connectionGeneration: 1,
      awaitingSessionStatus: false,
      nowMs: 1200,
    });
    const active = useWatchStore.getState().active!;
    const [tA, tB] = active.topics;
    useWatchStore.getState().applyWorkerProjection({
      watchId: active.watchId,
      meetingEpoch: 1,
      policyGeneration: 1,
      inputVersion: 1,
      projections: {
        [tA!.topicId]: { topicId: tA!.topicId, state: 'clear', refs: [] },
        [tB!.topicId]: { topicId: tB!.topicId, state: 'review', refs: [] },
      },
      counts: { clear: 1, review: 1, unseen: 0, incomplete: 0 },
      coverageGap: false,
    });

    const { rerender } = render(<TrackingPanel />);
    // Filter to "已明确" which hides tB ("待核对").
    fireEvent.click(screen.getByRole('button', { name: '已明确 1' }));
    expect(screen.queryByText('议题 B：库存释放顺序？')).not.toBeInTheDocument();

    // Open topic B via focusTopicRequest -> filter resets to "全部", item highlighted & focused.
    rerender(<TrackingPanel focusTopicRequest={{ topicId: tB!.topicId, seq: 1 }} />);
    const item = await screen.findByText('议题 B：库存释放顺序？');
    const li = item.closest('li')!;
    expect(li).toHaveAttribute('data-topic-id', tB!.topicId);
    expect(li).toHaveAttribute('data-highlighted', 'true');
    await waitFor(() => expect(document.activeElement).toBe(li));

    // Subsequent worker projection must NOT steal focus or reset user's active filter.
    fireEvent.click(screen.getByRole('button', { name: '已明确 1' }));
    expect(screen.queryByText('议题 B：库存释放顺序？')).toBeNull();
    const input = screen.getByPlaceholderText(/新增关注问题/);
    input.focus();
    expect(document.activeElement).toBe(input);
    const curr = useWatchStore.getState().active!;
    act(() => {
      expect(
        useWatchStore.getState().applyWorkerProjection({
          watchId: curr.watchId,
          meetingEpoch: curr.meetingEpoch,
          policyGeneration: curr.policyGeneration,
          inputVersion: 2,
          projections: curr.projections,
          counts: curr.counts,
          coverageGap: false,
        }),
      ).toBe(true);
    });
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(document.activeElement).toBe(input);
    expect(screen.queryByText('议题 B：库存释放顺序？')).toBeNull();
  });

  it('recovers subscription with bounded retry when floating opens before main binds', async () => {
    const main = makeWindow(DIST);
    const floating = makeWindow(`${DIST}?window=floating`);
    const relay = new WatchRelayHost({
      getMainWindow: () => main as never,
      getFloatingWindow: () => floating as never,
      distIndexUrl: DIST,
    });
    const me = { sender: main.webContents, senderFrame: main.webContents.mainFrame };
    const fe = { sender: floating.webContents, senderFrame: floating.webContents.mainFrame };
    const meetingId = 'mtg_late_bind';

    const join = vi.fn(async (input: unknown) => relay.join(fe as never, input));
    window.copilotBridge = {
      watch: {
        join,
        bind: vi.fn(),
        publish: vi.fn(),
        clear: async (input: unknown) => relay.clear(fe as never, input),
        sendIntent: async (input: unknown) => relay.sendIntent(fe as never, input),
        onEvent: (fn: (ev: Record<string, unknown>) => void) => {
          floating.listeners.add(fn);
          return () => floating.listeners.delete(fn);
        },
      },
    } as never;

    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({ bridgeAvailable: true, wsState: 'connected', apiClient: null });
    useMeetingStore.setState({
      meetingId,
      hydratedMeetingId: meetingId,
      meetingState: 'listening',
      sourceMode: 'live',
    });

    const view = render(<FloatingOverlayView />);
    await waitFor(() => expect(join).toHaveBeenCalledTimes(1));
    expect(main.sent.some((x) => x.type === 'ready')).toBe(false);

    // Main finishes binding shortly after floating mounted -> bounded retry succeeds.
    const bindLate = relay.bind(me as never, { meetingId, watchId: '5'.repeat(32) });
    if (!bindLate.ok) throw new Error('late bind failed');
    await waitFor(() => expect(main.sent.some((x) => x.type === 'ready')).toBe(true), { timeout: 2000 });
    expect(join.mock.calls.length).toBeGreaterThanOrEqual(2);
    view.unmount();
  });

  it('revokes link on collapse, rejects snapshots while folded, and rejoins with fresh link on expand', async () => {
    const main = makeWindow(DIST);
    const floating = makeWindow(`${DIST}?window=floating`);
    const relay = new WatchRelayHost({
      getMainWindow: () => main as never,
      getFloatingWindow: () => floating as never,
      distIndexUrl: DIST,
    });
    const me = { sender: main.webContents, senderFrame: main.webContents.mainFrame };
    const fe = { sender: floating.webContents, senderFrame: floating.webContents.mainFrame };
    const meetingId = 'mtg_collapse_1';
    const bind1 = relay.bind(me as never, { meetingId, watchId: '6'.repeat(32) });
    if (!bind1.ok) throw new Error('bind failed');

    const join = vi.fn(async (input: unknown) => relay.join(fe as never, input));
    window.copilotBridge = {
      watch: {
        join,
        bind: vi.fn(),
        publish: vi.fn(),
        clear: async (input: unknown) => relay.clear(fe as never, input),
        sendIntent: async (input: unknown) => relay.sendIntent(fe as never, input),
        onEvent: (fn: (ev: Record<string, unknown>) => void) => {
          floating.listeners.add(fn);
          return () => floating.listeners.delete(fn);
        },
      },
    } as never;

    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({ bridgeAvailable: true, wsState: 'connected', apiClient: null });
    useMeetingStore.setState({
      meetingId,
      hydratedMeetingId: meetingId,
      meetingState: 'listening',
      sourceMode: 'live',
    });

    const view = render(<FloatingOverlayView />);
    await waitFor(() => expect(join).toHaveBeenCalledTimes(1));
    const oldLink = String(main.sent.find((x) => x.type === 'ready')?.link ?? '');
    act(() => {
      expect(
        relay.publish(me as never, {
          binding: bind1.value.binding,
          link: oldLink,
          revision: 1,
          items: [{ topicId: '7'.repeat(32), question: 'Before fold', state: 'review' }],
        }).ok,
      ).toBe(true);
    });
    const strip = () => screen.queryByTestId('floating-w28-watch-strip');
    await waitFor(() => expect(strip()?.textContent).toContain('Before fold'));

    // Collapse floating overlay -> detaches old link immediately and rejects publishes while folded.
    fireEvent.click(screen.getByTestId('floating-collapse-btn'));
    await screen.findByTestId('floating-expand-btn');
    await waitFor(() => expect(main.sent.some((x) => x.type === 'detached' && x.link === oldLink)).toBe(true));
    let acceptedWhileFolded = true;
    act(() => {
      acceptedWhileFolded = relay.publish(me as never, {
        binding: bind1.value.binding,
        link: oldLink,
        revision: 2,
        items: [{ topicId: '8'.repeat(32), question: 'While folded', state: 'review' }],
      }).ok;
    });
    expect(acceptedWhileFolded).toBe(false);

    // Expand -> rejoins with a brand new link and displays fresh snapshot (never folded snapshot).
    fireEvent.click(screen.getByTestId('floating-expand-btn'));
    await waitFor(() => expect(join).toHaveBeenCalledTimes(2));
    const readyEvents = main.sent.filter((x) => x.type === 'ready');
    const newLink = String(readyEvents[readyEvents.length - 1]?.link ?? '');
    expect(newLink).not.toBe(oldLink);
    act(() => {
      expect(
        relay.publish(me as never, {
          binding: bind1.value.binding,
          link: newLink,
          revision: 1,
          items: [{ topicId: '9'.repeat(32), question: 'After expand', state: 'clear' }],
        }).ok,
      ).toBe(true);
    });
    await waitFor(() => expect(strip()?.textContent).toContain('After expand'));
    expect(strip()?.textContent).not.toContain('While folded');
    view.unmount();
  });
});
