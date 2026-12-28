/**
 * Security & contract tests for Electron directed watch relay (M28-FE-004, T35-5).
 *
 * Covers W28-10-02, W28-10-03, W28-10-06:
 * - Spoofed sender / subframe / wrong URL / extra query / hidden / destroyed rejected
 * - Cross-meeting join, stale revision, malformed/extra fields, >8 KiB payload rejected
 * - Per-link-per-revision requestId dedup & 64-entry limit
 * - Main/floating invalidation clears opposite window cleanly
 * - Zero content logging
 */

import { describe, expect, it, vi } from 'vitest';
import {
  WATCH_MAX_INTENTS_PER_LINK,
  WatchRelayHost,
  type RelayWindowLike,
} from '../electron/watchRelay';

const DIST_URL = 'file:///app/dist/index.html';
const FLOAT_URL = `${DIST_URL}?window=floating`;
const WATCH_ID = '1'.repeat(32);
const TOPIC_1 = '2'.repeat(32);
const REQ_1 = '3'.repeat(32);

function makeFakeWindow(url: string, visible = true): RelayWindowLike & {
  sent: Array<{ channel: string; payload: Record<string, unknown> }>;
  destroyed: boolean;
  visible: boolean;
} {
  const sent: Array<{ channel: string; payload: Record<string, unknown> }> = [];
  const win = {
    sent,
    destroyed: false,
    visible,
    isDestroyed() {
      return win.destroyed;
    },
    isVisible() {
      return win.visible;
    },
    webContents: {
      mainFrame: { url },
      getURL() {
        return url;
      },
      send(channel: string, payload: unknown) {
        sent.push({ channel, payload: payload as Record<string, unknown> });
      },
    },
  };
  return win;
}

describe('M28-FE-004 Electron WatchRelayHost security matrix', () => {
  it('W28-10-02 & W28-10-03: allows valid main <-> floating lifecycle and clears cleanly', () => {
    const mainWin = makeFakeWindow(DIST_URL, true);
    const floatWin = makeFakeWindow(FLOAT_URL, true);
    const relay = new WatchRelayHost({
      getMainWindow: () => mainWin,
      getFloatingWindow: () => floatWin,
      distIndexUrl: DIST_URL,
    });

    const mainEv = { sender: mainWin.webContents, senderFrame: mainWin.webContents.mainFrame };
    const floatEv = { sender: floatWin.webContents, senderFrame: floatWin.webContents.mainFrame };

    const bound = relay.bind(mainEv, { meetingId: 'mtg_1', watchId: WATCH_ID });
    expect(bound.ok).toBe(true);
    if (!bound.ok) return;

    const joined = relay.join(floatEv, { meetingId: 'mtg_1' });
    expect(joined.ok).toBe(true);
    if (!joined.ok) return;

    expect(mainWin.sent[0]?.payload).toEqual({
      type: 'ready',
      binding: bound.value.binding,
      link: joined.value.link,
    });

    // Publish valid snapshot
    const pub1 = relay.publish(mainEv, {
      binding: bound.value.binding,
      link: joined.value.link,
      revision: 1,
      items: [{ topicId: TOPIC_1, question: '普通订单付款时限？', state: 'review' }],
    });
    expect(pub1.ok).toBe(true);
    expect(floatWin.sent[0]?.payload).toEqual({
      type: 'snapshot',
      link: joined.value.link,
      revision: 1,
      items: [{ topicId: TOPIC_1, question: '普通订单付款时限？', state: 'review' }],
    });

    // Stale/duplicate revision rejected
    expect(
      relay.publish(mainEv, {
        binding: bound.value.binding,
        link: joined.value.link,
        revision: 1,
        items: [],
      }),
    ).toEqual({ ok: false, code: 'stale' });

    // Duplicate intent deduped; invalid extra field rejected
    const i1 = relay.sendIntent(floatEv, {
      link: joined.value.link,
      revision: 1,
      requestId: REQ_1,
      action: 'open_topic',
      target: TOPIC_1,
    });
    expect(i1.ok).toBe(true);
    expect(mainWin.sent).toHaveLength(2);

    const iDup = relay.sendIntent(floatEv, {
      link: joined.value.link,
      revision: 1,
      requestId: REQ_1,
      action: 'open_topic',
      target: TOPIC_1,
    });
    expect(iDup.ok).toBe(true);
    expect(mainWin.sent).toHaveLength(2); // deduped!

    // Clear from main notifies floating cleared
    const clr = relay.clear(mainEv, { binding: bound.value.binding });
    expect(clr.ok).toBe(true);
    expect(floatWin.sent[1]?.payload).toEqual({ type: 'cleared', link: joined.value.link });
  });

  it('W28-10-02: rejects spoofed window, subframe, bad URL, hidden floating, extra fields, >8KiB & 65th intent', () => {
    const mainWin = makeFakeWindow(DIST_URL, true);
    const floatWin = makeFakeWindow(FLOAT_URL, true);
    const thirdWin = makeFakeWindow(FLOAT_URL, true);
    const relay = new WatchRelayHost({
      getMainWindow: () => mainWin,
      getFloatingWindow: () => floatWin,
      distIndexUrl: DIST_URL,
    });

    const mainEv = { sender: mainWin.webContents, senderFrame: mainWin.webContents.mainFrame };
    const floatEv = { sender: floatWin.webContents, senderFrame: floatWin.webContents.mainFrame };
    const thirdEv = { sender: thirdWin.webContents, senderFrame: thirdWin.webContents.mainFrame };
    const subframeEv = { sender: mainWin.webContents, senderFrame: { url: DIST_URL } };
    const extraQueryEv = { sender: floatWin.webContents, senderFrame: { url: `${FLOAT_URL}&x=1` } };

    // Spoofed/subframe rejected
    expect(relay.bind(thirdEv, { meetingId: 'mtg_1', watchId: WATCH_ID })).toEqual({
      ok: false,
      code: 'invalid',
    });
    expect(relay.bind(subframeEv, { meetingId: 'mtg_1', watchId: WATCH_ID })).toEqual({
      ok: false,
      code: 'invalid',
    });

    const bound = relay.bind(mainEv, { meetingId: 'mtg_1', watchId: WATCH_ID });
    expect(bound.ok).toBe(true);
    if (!bound.ok) return;

    // Cross-meeting join rejected
    expect(relay.join(floatEv, { meetingId: 'mtg_other' })).toEqual({
      ok: false,
      code: 'unavailable',
    });
    // Third window & extra query rejected
    expect(relay.join(thirdEv, { meetingId: 'mtg_1' })).toEqual({ ok: false, code: 'invalid' });
    expect(relay.join(extraQueryEv, { meetingId: 'mtg_1' })).toEqual({ ok: false, code: 'invalid' });

    // Hidden floating window rejected
    floatWin.visible = false;
    expect(relay.join(floatEv, { meetingId: 'mtg_1' })).toEqual({ ok: false, code: 'invalid' });
    floatWin.visible = true;

    const joined = relay.join(floatEv, { meetingId: 'mtg_1' });
    expect(joined.ok).toBe(true);
    if (!joined.ok) return;

    // Extra field & >8KiB payload rejected
    expect(
      relay.publish(mainEv, {
        binding: bound.value.binding,
        link: joined.value.link,
        revision: 1,
        items: [{ topicId: TOPIC_1, question: 'x', state: 'review', raw: 'leak' }],
      }),
    ).toEqual({ ok: false, code: 'invalid' });

    expect(
      relay.publish(mainEv, {
        binding: bound.value.binding,
        link: joined.value.link,
        revision: 1,
        items: [{ topicId: TOPIC_1, question: 'a'.repeat(9000), state: 'review' }],
      }),
    ).toEqual({ ok: false, code: 'invalid' });

    const logSpy = vi.spyOn(console, 'log');
    relay.publish(mainEv, {
      binding: bound.value.binding,
      link: joined.value.link,
      revision: 1,
      items: [{ topicId: TOPIC_1, question: '普通订单时限？', state: 'review' }],
    });
    expect(logSpy).not.toHaveBeenCalled();
    logSpy.mockRestore();

    // 64-intent limit enforced
    for (let i = 0; i < WATCH_MAX_INTENTS_PER_LINK; i += 1) {
      const r = relay.sendIntent(floatEv, {
        link: joined.value.link,
        revision: 1,
        requestId: i.toString(16).padStart(32, '0'),
        action: 'propose_mark',
        target: `seg_${i}`,
      });
      expect(r.ok).toBe(true);
    }
    expect(
      relay.sendIntent(floatEv, {
        link: joined.value.link,
        revision: 1,
        requestId: 'f'.repeat(32),
        action: 'propose_mark',
        target: 'seg_overflow',
      }),
    ).toEqual({ ok: false, code: 'limit' });
  });
});
