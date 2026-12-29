/**
 * Renderer wrapper over controlled `window.copilotBridge.watch` (M28-FE-004).
 *
 * Completely inert when `!isW28WatchRelayEnabled()` or bridge is absent.
 * Never uses BroadcastChannel, localStorage, or sessionStorage.
 */

import type { WatchRelayBridge, WatchRelaySnapshotItem } from '../types/bridge';
import { isW28WatchRelayEnabled } from './registry';

function getWatchBridge(): WatchRelayBridge | null {
  if (!isW28WatchRelayEnabled()) return null;
  const bridge = typeof window !== 'undefined' ? window.copilotBridge?.watch : undefined;
  if (
    bridge &&
    typeof bridge.bind === 'function' &&
    typeof bridge.join === 'function' &&
    typeof bridge.publish === 'function' &&
    typeof bridge.sendIntent === 'function' &&
    typeof bridge.clear === 'function' &&
    typeof bridge.onEvent === 'function'
  ) {
    return bridge;
  }
  return null;
}

export interface MainWatchPublisher {
  bind(meetingId: string, watchId: string): Promise<string | null>;
  publish(link: string, items: WatchRelaySnapshotItem[]): Promise<boolean>;
  clear(): Promise<void>;
  onEvent(
    handler: (ev: {
      type: 'ready' | 'detached' | 'intent';
      link: string;
      action?: 'open_topic' | 'propose_mark';
      target?: string;
    }) => void,
  ): () => void;
}

export function createMainWatchPublisher(overrideBridge?: WatchRelayBridge | null): MainWatchPublisher {
  const bridge = overrideBridge !== undefined ? overrideBridge : getWatchBridge();
  let currentBinding: string | null = null;
  let bindSeq = 0;
  let disposed = false;
  const revByLink = new Map<string, number>();

  return {
    async bind(meetingId, watchId) {
      if (!bridge) return null;
      disposed = false;
      const mySeq = ++bindSeq;
      const res = await bridge.bind({ meetingId, watchId });
      if (!res.ok) return null;
      if (disposed || mySeq !== bindSeq) {
        // Unmounted or rebound while IPC was in flight; release orphaned binding immediately.
        await bridge.clear({ binding: res.value.binding });
        return null;
      }
      currentBinding = res.value.binding;
      revByLink.clear();
      return currentBinding;
    },
    async publish(link, items) {
      if (!bridge || !currentBinding) return false;
      const nextRev = (revByLink.get(link) ?? 0) + 1;
      revByLink.set(link, nextRev);
      const res = await bridge.publish({
        binding: currentBinding,
        link,
        revision: nextRev,
        items: items.slice(0, 6),
      });
      return res.ok;
    },
    async clear() {
      disposed = true;
      bindSeq += 1;
      if (!bridge || !currentBinding) return;
      const binding = currentBinding;
      currentBinding = null;
      revByLink.clear();
      await bridge.clear({ binding });
    },
    onEvent(handler) {
      if (!bridge) return () => {};
      return bridge.onEvent((raw) => {
        if (!currentBinding || raw.binding !== currentBinding) return;
        const type = raw.type;
        const link = typeof raw.link === 'string' ? raw.link : '';
        if (!link) return;
        if (type === 'ready' || type === 'detached') {
          handler({ type, link });
          return;
        }
        if (
          type === 'intent' &&
          (raw.action === 'open_topic' || raw.action === 'propose_mark') &&
          typeof raw.target === 'string'
        ) {
          handler({ type: 'intent', link, action: raw.action, target: raw.target });
        }
      });
    },
  };
}

export interface FloatingWatchSubscriber {
  join(meetingId: string): Promise<string | null>;
  isJoined(): boolean;
  sendIntent(action: 'open_topic' | 'propose_mark', target: string, requestId: string): Promise<boolean>;
  clear(): Promise<void>;
  onSnapshot(handler: (items: WatchRelaySnapshotItem[]) => void): () => void;
  onCleared(handler: () => void): () => void;
}

export function createFloatingWatchSubscriber(
  overrideBridge?: WatchRelayBridge | null,
): FloatingWatchSubscriber {
  const bridge = overrideBridge !== undefined ? overrideBridge : getWatchBridge();
  let currentLink: string | null = null;
  let currentRevision = 0;
  let joinSeq = 0;
  let snapshotCb: ((items: WatchRelaySnapshotItem[]) => void) | null = null;
  let clearedCb: (() => void) | null = null;
  let unsub: (() => void) | null = null;

  function ensureListening() {
    if (!bridge || unsub) return;
    unsub = bridge.onEvent((raw) => {
      if (!currentLink || raw.link !== currentLink) return;
      if (raw.type === 'cleared') {
        currentLink = null;
        currentRevision = 0;
        clearedCb?.();
        return;
      }
      if (
        raw.type === 'snapshot' &&
        typeof raw.revision === 'number' &&
        Number.isSafeInteger(raw.revision) &&
        raw.revision > currentRevision &&
        Array.isArray(raw.items) &&
        raw.items.length <= 6
      ) {
        currentRevision = raw.revision;
        snapshotCb?.(raw.items as WatchRelaySnapshotItem[]);
      }
    });
  }

  return {
    async join(meetingId) {
      if (!bridge) return null;
      ensureListening();
      const mySeq = ++joinSeq;
      const res = await bridge.join({ meetingId });
      if (!res.ok) return null;
      if (mySeq !== joinSeq) {
        await bridge.clear({ link: res.value.link });
        return null;
      }
      currentLink = res.value.link;
      currentRevision = 0;
      return currentLink;
    },
    isJoined() {
      return currentLink !== null;
    },
    async sendIntent(action, target, requestId) {
      if (!bridge || !currentLink || currentRevision < 1) return false;
      const res = await bridge.sendIntent({
        link: currentLink,
        revision: currentRevision,
        requestId,
        action,
        target,
      });
      return res.ok;
    },
    async clear() {
      joinSeq += 1;
      const link = currentLink;
      currentLink = null;
      currentRevision = 0;
      unsub?.();
      unsub = null;
      if (bridge && link) {
        await bridge.clear({ link });
      }
    },
    onSnapshot(handler) {
      snapshotCb = handler;
      ensureListening();
      return () => {
        if (snapshotCb === handler) snapshotCb = null;
      };
    },
    onCleared(handler) {
      clearedCb = handler;
      ensureListening();
      return () => {
        if (clearedCb === handler) clearedCb = null;
      };
    },
  };
}
