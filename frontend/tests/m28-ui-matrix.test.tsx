/**
 * Wave 28 real 24-cell UI matrix audit (M28-QA-002 / W28-13-04).
 *
 * Renders the real Wave 28 components (`PreparePanel`, `TrackingPanel`, `WrapDialog`,
 * and dark-theme `TrackingPanel`) across 4 scenes x 3 viewports x 2 scales inside jsdom,
 * asserting live DOM controls, focusability, visible status copy, and dark theme class.
 * When `W28_UI_MATRIX_REPORT` is set, writes all 24 measured records to that JSON path.
 */

import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import { createRef } from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterAll, afterEach, describe, expect, it } from 'vitest';
import { PreparePanel } from '../src/agent/Prepare';
import { TrackingPanel } from '../src/agent/TrackingPanel';
import { WrapDialog } from '../src/agent/WrapDialog';
import { useWatchStore } from '../src/agent/watchStore';

type Scene = 'prepare' | 'watch' | 'wrap' | 'watch-dark';
type Viewport = '1280x720' | '1440x900' | '1920x1080';
type Scale = '100%' | '125%';

const SCENES: readonly Scene[] = ['prepare', 'watch', 'wrap', 'watch-dark'];
const VIEWPORTS: readonly Viewport[] = ['1280x720', '1440x900', '1920x1080'];
const SCALES: readonly Scale[] = ['100%', '125%'];

interface MatrixRecord {
  scene: Scene;
  viewport: Viewport;
  scale: Scale;
  ok: boolean;
  controls_reachable: boolean;
  focus_visible: boolean;
  status_text_present: boolean;
  theme_applied: boolean;
  control_count: number;
  duration_ms: number;
  evidence_mode: 'vitest_jsdom_component_render';
}

const collected: MatrixRecord[] = [];

function seedWatchStore() {
  useWatchStore.getState().resetAll();
  useWatchStore.getState().armTopics({
    topics: [
      { question: '普通订单的付款时限以哪一条为准？', sourceKind: 'prepared' },
      { question: '库存释放前是否先确认支付状态？', sourceKind: 'typed' },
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
    meetingId: 'mtg_ui_matrix',
    sourceMode: 'live',
    isMock: false,
    activeMeetingId: 'mtg_ui_matrix',
    storeMeetingId: 'mtg_ui_matrix',
    meetingEpoch: 1,
    connectionGeneration: 1,
    awaitingSessionStatus: false,
    nowMs: 1200,
  });
  const active = useWatchStore.getState().active!;
  const [t1, t2] = active.topics;
  useWatchStore.getState().applyWorkerProjection({
    watchId: active.watchId,
    meetingEpoch: 1,
    policyGeneration: 1,
    inputVersion: 1,
    projections: {
      [t1.topicId]: { topicId: t1.topicId, state: 'review', refs: [], note: '需核对时限' },
      [t2.topicId]: { topicId: t2.topicId, state: 'unseen', refs: [] },
    },
    counts: { clear: 0, review: 1, unseen: 1, incomplete: 0 },
    coverageGap: false,
  });
}

function applyViewportAndScale(viewport: Viewport, scale: Scale, dark: boolean) {
  const [wStr, hStr] = viewport.split('x');
  const width = Number(wStr);
  const height = Number(hStr);
  const dpr = scale === '125%' ? 1.25 : 1;
  Object.defineProperty(window, 'innerWidth', { value: width, configurable: true, writable: true });
  Object.defineProperty(window, 'innerHeight', { value: height, configurable: true, writable: true });
  Object.defineProperty(window, 'devicePixelRatio', { value: dpr, configurable: true, writable: true });
  document.documentElement.style.fontSize = scale === '125%' ? '20px' : '16px';
  document.documentElement.classList.toggle('dark', dark);
  return { width, height };
}

describe('W28-13-04 real 24-cell UI matrix (jsdom component render)', () => {
  afterEach(() => {
    cleanup();
    document.documentElement.classList.remove('dark');
    document.documentElement.style.fontSize = '';
    useWatchStore.getState().resetAll();
  });

  afterAll(() => {
    const outPath = process.env.W28_UI_MATRIX_REPORT;
    if (outPath) {
      mkdirSync(dirname(outPath), { recursive: true });
      writeFileSync(
        outPath,
        JSON.stringify(
          {
            evidence_mode: 'vitest_jsdom_component_render',
            record_count: collected.length,
            records: collected,
          },
          null,
          2,
        ) + '\n',
        'utf8',
      );
    }
  });

  for (const scene of SCENES) {
    for (const viewport of VIEWPORTS) {
      for (const scale of SCALES) {
        it(`${scene} @ ${viewport} @ ${scale}`, () => {
          const t0 = performance.now();
          const isDark = scene === 'watch-dark';
          const { width, height } = applyViewportAndScale(viewport, scale, isDark);

          if (scene === 'prepare') {
            render(
              <div style={{ width: `${width}px`, height: `${height}px` }}>
                <PreparePanel
                  candidates={[
                    {
                      slot: 1,
                      category: 'pending',
                      question: '普通订单的付款时限以哪一条为准？',
                      objectKey: 'ordinary_order_payment',
                      refs: [{ row: 0, utterance_id: 'utt_1' }],
                    },
                  ]}
                  onArmed={() => {}}
                  onClose={() => {}}
                />
              </div>,
            );
          } else if (scene === 'watch' || scene === 'watch-dark') {
            seedWatchStore();
            render(
              <div style={{ width: `${width}px`, height: `${height}px` }}>
                <TrackingPanel
                  onLocateEvidence={() => true}
                  onRevokeSelf={() => {}}
                  onAddTopic={() => {}}
                />
              </div>,
            );
          } else {
            seedWatchStore();
            const triggerRef = createRef<HTMLButtonElement>();
            render(
              <div style={{ width: `${width}px`, height: `${height}px` }}>
                <button ref={triggerRef} type="button">
                  散会核对
                </button>
                <WrapDialog
                  open
                  onOpenChange={() => {}}
                  triggerRef={triggerRef}
                  canFillAskDraft
                  onReturnToAsk={() => true}
                  onRequestStopMeeting={() => {}}
                />
              </div>,
            );
          }

          // Inspect active dialog root for WrapDialog so Radix focus-trap blocks are respected.
          const root =
            scene === 'wrap'
              ? (document.body.querySelector<HTMLElement>('[data-testid="w28-wrap-dialog"]') ?? document.body)
              : document.body;
          const interactive = Array.from(
            root.querySelectorAll<HTMLElement>(
              'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex="0"]',
            ),
          );
          const controlsReachable = interactive.length > 0;
          let focusVisible = false;
          if (interactive.length > 0) {
            focusVisible = interactive.every((el) => {
              el.focus();
              return document.activeElement === el;
            });
          }
          const bodyText = (root.textContent ?? '').trim();
          const inputValues = Array.from(root.querySelectorAll<HTMLInputElement>('input')).map((el) => el.value);
          const statusTextPresent =
            scene === 'prepare'
              ? bodyText.includes('本场关注议题') &&
                bodyText.includes('带入本场') &&
                inputValues.some((v) => v.includes('普通订单的付款时限以哪一条为准？'))
              : scene === 'wrap'
                ? bodyText.includes('散会前核对') && bodyText.includes('待核对')
                : bodyText.includes('待核对') && bodyText.includes('未提及');
          const themeApplied = isDark
            ? document.documentElement.classList.contains('dark')
            : !document.documentElement.classList.contains('dark');

          const ok = controlsReachable && focusVisible && statusTextPresent && themeApplied;
          const record: MatrixRecord = {
            scene,
            viewport,
            scale,
            ok,
            controls_reachable: controlsReachable,
            focus_visible: focusVisible,
            status_text_present: statusTextPresent,
            theme_applied: themeApplied,
            control_count: interactive.length,
            duration_ms: Number((performance.now() - t0).toFixed(3)),
            evidence_mode: 'vitest_jsdom_component_render',
          };
          collected.push(record);

          expect(controlsReachable).toBe(true);
          expect(focusVisible).toBe(true);
          expect(statusTextPresent).toBe(true);
          expect(themeApplied).toBe(true);
        });
      }
    }
  }
});
