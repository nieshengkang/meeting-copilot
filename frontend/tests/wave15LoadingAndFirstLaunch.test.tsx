// @vitest-environment jsdom
import fs from 'node:fs';
import path from 'node:path';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SPLASH_ACTION_CHANNEL, SPLASH_STATE_CHANNEL } from '../electron/types';
import {
  buildSplashStages,
  resolveInitialWindowTheme,
  SplashHandoffCoordinator,
  SplashStateBuffer,
} from '../electron/windowChrome';
import { App } from '../src/App';
import { FirstLaunchWelcome } from '../src/components/FirstLaunchWelcome';
import { DocumentManagerTab } from '../src/components/kb/DocumentManagerTab';
import { ExplainCardStream } from '../src/components/meeting/ExplainCardStream';
import {
  AppShellBootSkeleton,
  DocumentListSkeleton,
  DocumentPreviewSkeleton,
  ExplainSectionSkeleton,
  GlossaryListSkeleton,
  HistoryDetailPaperSkeleton,
  HistoryListSkeleton,
  UsageChartSkeleton,
  UsageKpiSkeletonRow,
  UsageTableSkeleton,
} from '../src/components/ui';
import { useDeferredLoading } from '../src/hooks/useDeferredLoading';
import { MeetingPage } from '../src/pages/MeetingPage';
import { UsageOverviewPage } from '../src/pages/UsageOverviewPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import type { CopilotBridgeApi } from '../src/types/bridge';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { shouldAutoShowProductTour, useThemeStore } from '../src/stores/themeStore';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

describe('Wave 15 — Desktop Splash (Screen N), First-Launch (Screen O) & Global Skeletons (Screen P)', () => {
  beforeEach(() => {
    window.localStorage.clear();
    useThemeStore.getState().reset();
    useMeetingStore.getState().reset();
    useSettingsStore.setState({
      settings: structuredClone(DEFAULT_APP_SETTINGS),
      hasLoadedSettings: false,
      loading: false,
      audioDevices: null,
      connectivityResults: {},
    });
    useKbStore.setState({ kbs: [], loadingKbs: false });
    useConnectionStore.setState({
      bridgeAvailable: false,
      connection: null,
      appStatus: null,
      wsState: 'disconnected',
      serverStatus: null,
      apiClient: null,
      wsClient: null,
      lastWsError: null,
    });
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
    delete window.copilotBridge;
  });

  describe('M15-FE-001: Splash Screen N & Electron Shell Helpers', () => {
    it('restores saved user window theme first, falling back to system preference on first launch (OD-025)', () => {
      expect(resolveInitialWindowTheme('dark', false)).toBe('dark');
      expect(resolveInitialWindowTheme('light', true)).toBe('light');
      expect(resolveInitialWindowTheme(undefined, true)).toBe('dark');
      expect(resolveInitialWindowTheme(undefined, false)).toBe('light');
      expect(resolveInitialWindowTheme('invalid', true)).toBe('dark');
    });

    it('builds honest 4-stage boot stepper including slow warm-up elapsed seconds and error state (OD-027)', () => {
      const normalStages = buildSplashStages(1);
      expect(normalStages).toHaveLength(4);
      expect(normalStages[0].state).toBe('done');
      expect(normalStages[1].state).toBe('active');
      expect(normalStages[1].meta).toBe('进行中');
      expect(normalStages[2].state).toBe('pending');

      const slowStages = buildSplashStages(1, { slowElapsedSec: 6 });
      expect(slowStages[1].label).toContain('首次预热较慢');
      expect(slowStages[1].meta).toBe('已用 6s');

      const errStages = buildSplashStages(1, { failedAtIndex: 1 });
      expect(errStages[1].state).toBe('error');
      expect(errStages[1].meta).toBe('启动异常');

      const readyStages = buildSplashStages(4);
      expect(readyStages.every((s) => s.state === 'done')).toBe(true);
      expect(readyStages[3].meta).toBe('就绪');
    });

    it('supports pauseForErrorRecovery, resumeAfterRetry, and forceEnterNow on SplashHandoffCoordinator', () => {
      vi.useFakeTimers();
      const onHandoff = vi.fn();
      const coordinator = new SplashHandoffCoordinator({
        minDisplayMs: 1000,
        maxWaitMs: 5000,
        onHandoff,
      });

      coordinator.markSplashShown();
      coordinator.markMainReady();
      coordinator.pauseForErrorRecovery();
      expect(coordinator.isPausedForError()).toBe(true);

      // Even after maxWaitMs elapses, error recovery screen stays visible for user action
      vi.advanceTimersByTime(10_000);
      expect(onHandoff).not.toHaveBeenCalled();

      // User clicks Retry -> coordinator resumes waiting and accepts backend settle
      coordinator.resumeAfterRetry();
      expect(coordinator.isPausedForError()).toBe(false);
      coordinator.markBackendSettled();
      expect(onHandoff).toHaveBeenCalledTimes(1);
      expect(onHandoff).toHaveBeenCalledWith('ready');
      coordinator.dispose();

      // Separate test for "仍进入界面" (forceEnterNow)
      const onForce = vi.fn();
      const errCoord = new SplashHandoffCoordinator({
        minDisplayMs: 1000,
        maxWaitMs: 5000,
        onHandoff: onForce,
      });
      errCoord.pauseForErrorRecovery();
      errCoord.forceEnterNow();
      expect(onForce).toHaveBeenCalledTimes(1);
      expect(onForce).toHaveBeenCalledWith('ready');
      errCoord.dispose();
    });

    it('resets SplashStateBuffer cleanly on user retry while preserving theme and version', () => {
      const buffer = new SplashStateBuffer({
        theme: 'dark',
        version: '1.8.0',
        progress: 24,
        mode: 'normal',
      });
      buffer.markDomReady();
      buffer.merge({
        progress: 58,
        mode: 'error',
        errorTitle: '启动超时',
      });

      const resetSnap = buffer.resetForRetry({
        progress: 56,
        status: '正在重新启动引擎…',
        stages: buildSplashStages(1),
      });
      expect(resetSnap?.theme).toBe('dark');
      expect(resetSnap?.version).toBe('1.8.0');
      expect(resetSnap?.progress).toBe(56);
      expect(resetSnap?.mode).toBe('normal');
      expect(resetSnap?.errorTitle).toBeUndefined();
    });

    it('enforces Screen N strict zero-script CSP, no external assets, and recovery hooks in public/splash.html', () => {
      const splashPath = path.resolve(__dirname, '..', 'public', 'splash.html');
      const html = fs.readFileSync(splashPath, 'utf-8');

      expect(html).toContain("default-src 'none'; style-src 'unsafe-inline';");
      expect(html).not.toContain('<script');
      expect(html).not.toMatch(/https?:\/\/(?!www\.w3\.org\/2000\/svg)/i);
      expect(html).toContain('id="splash-stepper"');
      expect(html).toContain('id="splash-stage-0"');
      expect(html).toContain('id="splash-stage-3"');
      expect(html).toContain('id="splash-error-panel"');
      expect(html).toContain('id="splash-retry-btn"');
      expect(html).toContain('id="splash-logs-btn"');
      expect(html).toContain('id="splash-enter-btn"');
      expect(html).toContain('id="splash-metric"');
      expect(html).toContain('prefers-reduced-motion');

      const preloadPath = path.resolve(__dirname, '..', 'electron', 'splashPreload.ts');
      const preloadSrc = fs.readFileSync(preloadPath, 'utf-8');
      expect(preloadSrc).toContain(`'${SPLASH_STATE_CHANNEL}'`);
      expect(preloadSrc).toContain(`'${SPLASH_ACTION_CHANNEL}'`);
    });
  });

  describe('M15-FE-002: Global Skeleton & Boot Transition System (Screen P)', () => {
    it('renders accessible aria-busy skeletons across all 5 product surfaces with Anti-Fake usage label', () => {
      const { container } = render(
        <div>
          <AppShellBootSkeleton />
          <DocumentListSkeleton />
          <DocumentPreviewSkeleton />
          <GlossaryListSkeleton />
          <HistoryListSkeleton />
          <HistoryDetailPaperSkeleton bannerText="后台正在生成 7 段结构化纪要" />
          <UsageKpiSkeletonRow />
          <UsageChartSkeleton />
          <table>
            <tbody>
              <UsageTableSkeleton />
            </tbody>
          </table>
          <ExplainSectionSkeleton label="正在比对知识库历史需求…" />
        </div>,
      );

      expect(screen.getByTestId('app-shell-boot-skeleton')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByTestId('kb-doc-list-skeleton')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByTestId('kb-preview-skeleton')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByTestId('glossary-list-skeleton')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByTestId('history-list-skeleton')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByTestId('history-detail-skeleton')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByTestId('usage-kpi-loading')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByTestId('usage-daily-loading')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByText('骨架占位 · 非真实数值')).toBeInTheDocument();
      expect(screen.getByTestId('usage-provider-loading')).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByText('正在比对知识库历史需求…')).toBeInTheDocument();
      expect(container.querySelectorAll('.mc-skeleton').length).toBeGreaterThan(10);

      const cssPath = path.resolve(__dirname, '..', 'src', 'index.css');
      const css = fs.readFileSync(cssPath, 'utf-8');
      expect(css).toContain('.mc-skeleton::after');
      expect(css).toContain('prefers-reduced-motion: reduce');
    });

    it('shows AppShellBootSkeleton while App is syncing initial settings before revealing FirstLaunchWelcome', () => {
      const mockClient = new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:50000',
        token: 't'.repeat(64),
      });
      vi.spyOn(useConnectionStore.getState(), 'initialize').mockResolvedValue(undefined);
      vi.spyOn(useSettingsStore.getState(), 'loadSettings').mockResolvedValue(undefined);

      useConnectionStore.setState({ apiClient: mockClient });
      useSettingsStore.setState({ hasLoadedSettings: false, loading: true });

      render(<App />);
      expect(screen.getByTestId('app-shell-boot-skeleton')).toBeInTheDocument();
      expect(screen.queryByTestId('first-launch-welcome')).not.toBeInTheDocument();

      act(() => {
        useSettingsStore.setState({ hasLoadedSettings: true, loading: false });
      });
      expect(screen.queryByTestId('app-shell-boot-skeleton')).not.toBeInTheDocument();
      expect(screen.getByTestId('first-launch-welcome')).toBeInTheDocument();
    });

    it('shows AppShellBootSkeleton immediately on Frame 0 in desktop mode and releases cleanly on backend error', () => {
      vi.spyOn(useConnectionStore.getState(), 'initialize').mockResolvedValue(undefined);
      window.copilotBridge = {
        getBackendConnection: vi.fn(),
        getAppStatus: vi.fn(),
        getSecretStatus: vi.fn(),
        saveSecrets: vi.fn(),
        clearSecret: vi.fn(),
        restartBackend: vi.fn(),
        onBackendStatusChange: vi.fn(() => () => undefined),
      } satisfies CopilotBridgeApi;

      render(<App />);
      expect(screen.getByTestId('app-shell-boot-skeleton')).toBeInTheDocument();

      act(() => {
        useConnectionStore.setState({
          bridgeAvailable: true,
          connection: {
            baseUrl: '',
            wsUrl: '',
            token: '',
            mode: 'managed',
            state: 'error',
            version: '1.7.1',
            error: 'backend failed',
          },
        });
      });
      expect(screen.queryByTestId('app-shell-boot-skeleton')).not.toBeInTheDocument();
    });

    it('renders Screen P2 ASR handshake strip during connecting and Screen P5 KPI skeleton during UsageOverviewPage load', () => {
      useConnectionStore.setState({ wsState: 'connected' });
      useSettingsStore.setState({
        settings: {
          ...structuredClone(DEFAULT_APP_SETTINGS),
          asr: { ...DEFAULT_APP_SETTINGS.asr, provider: 'volcengine', engine: 'seedasr_twopass' },
        },
      });
      useMeetingStore.setState({
        meetingState: 'listening',
        asrStatus: { loopback: 'connecting', mic: 'idle' },
      });

      const { unmount } = render(<MeetingPage isActive />);
      const handshake = screen.getByTestId('meeting-asr-handshake-bar');
      expect(handshake).toHaveAttribute('aria-busy', 'true');
      expect(handshake).toHaveTextContent('正在校验 WASAPI 双路设备并与火山豆包 Seed-ASR 建立加密握手');
      expect(handshake).toHaveTextContent('启动中…（禁用防连点）');
      unmount();

      const pendingFetch = vi.fn(() => new Promise<Response>(() => undefined));
      const pendingClient = new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:50000',
        token: 't'.repeat(64),
        fetchFn: pendingFetch,
      });
      useConnectionStore.setState({ apiClient: pendingClient });

      render(<UsageOverviewPage />);
      expect(screen.getByTestId('usage-kpi-loading')).toBeInTheDocument();
      expect(screen.getByTestId('usage-daily-loading')).toBeInTheDocument();
      expect(screen.getByTestId('usage-provider-loading')).toBeInTheDocument();
    });

    it('implements Screen P Tier 1 240ms anti-flicker deferral, P2 streaming card thinking & P3 spreadsheet stage bar', () => {
      vi.useFakeTimers();

      function DeferredProbe({ loading, immediate = false }: { loading: boolean; immediate?: boolean }) {
        const shown = useDeferredLoading(loading, { delayMs: 240, immediate });
        return <div data-testid="deferred-probe">{shown ? 'SKELETON' : 'IDLE'}</div>;
      }

      const { rerender, unmount } = render(<DeferredProbe loading />);
      expect(screen.getByTestId('deferred-probe')).toHaveTextContent('IDLE');

      // Fast < 240ms local query resolves silently with zero skeleton flash
      act(() => {
        vi.advanceTimersByTime(180);
      });
      expect(screen.getByTestId('deferred-probe')).toHaveTextContent('IDLE');
      rerender(<DeferredProbe loading={false} />);
      act(() => {
        vi.advanceTimersByTime(200);
      });
      expect(screen.getByTestId('deferred-probe')).toHaveTextContent('IDLE');

      // Slow >= 240ms query reveals skeleton cleanly
      rerender(<DeferredProbe loading />);
      act(() => {
        vi.advanceTimersByTime(250);
      });
      expect(screen.getByTestId('deferred-probe')).toHaveTextContent('SKELETON');
      unmount();
      vi.useRealTimers();

      // Screen P2 streaming AI card thinking + suggestion pill skeletons
      const { unmount: unmountExplain } = render(
        <ExplainCardStream
          segments={[
            {
              segment_id: 'seg-p2',
              meeting_id: 'm-p2',
              seq_num: 4,
              speaker_id: 'spk-remote-a',
              speaker_name: '远端 A',
              speaker_color: '#3370FF',
              start_ms: 0,
              end_ms: 4200,
              raw_text: '先按金额分档再走财务会签',
              utterance_ids: [],
              is_merged: false,
              status: 'streaming',
              explanation: {
                segment_id: 'seg-p2',
                verbosity: 'standard',
                sections: {
                  talk: '产品希望按金额分档触发会签',
                  logic: '',
                  relation: '',
                  questions: '',
                },
                content_md: '产品希望按金额分档触发会签',
                citations: [],
                model: 'qwen-plus',
                provider: 'dashscope',
                used_fallback: false,
                is_mock: false,
                latency_ms: 320,
                feedback: 0,
              },
            },
          ]}
          utterances={[]}
          verbosity="standard"
          explainingNow={false}
          regeneratingSegmentIds={{}}
          feedbackSubmittingIds={{}}
          canTriggerExplain
          onChangeVerbosity={vi.fn()}
          onClickCitation={vi.fn()}
          onRegenerate={vi.fn()}
          onFeedback={vi.fn()}
          onAskSegment={vi.fn()}
          onExplainNow={vi.fn()}
        />,
      );
      expect(screen.getByTestId('streaming-badge-seg-p2')).toHaveTextContent(
        '正在检索知识库并流式生成',
      );
      expect(screen.getByText('（正在流式输出）')).toBeInTheDocument();
      expect(
        screen.getByText('和以往需求的关系 · 正在匹配本地知识库出处…'),
      ).toBeInTheDocument();
      expect(screen.getByTestId('segment-questions-skeleton-seg-p2')).toHaveAttribute(
        'aria-busy',
        'true',
      );
      unmountExplain();

      // Screen P3 large-table upload/parse stage bar
      render(
        <DocumentManagerTab
          kbId="kb-1"
          kbName="资产权限知识库"
          documents={[]}
          loadingDocs={false}
          docActionMap={{}}
          uploadQueue={[
            {
              id: 'u-1',
              kbId: 'kb-1',
              file: new File(['sheet'], '资产权限矩阵-v3.xlsx'),
              filename: '资产权限矩阵-v3.xlsx',
              fileSize: 1024 * 640,
              status: 'uploading',
              progress: 62,
            },
          ]}
          onRequestUpload={vi.fn()}
          onClearFinishedUploads={vi.fn()}
          onToggleEnabled={vi.fn(async () => undefined)}
          onPreview={vi.fn(async () => undefined)}
          onReparse={vi.fn(async () => undefined)}
          onDelete={vi.fn(async () => undefined)}
        />,
      );
      const stageCard = screen.getByTestId('kb-upload-active-stage');
      expect(stageCard).toHaveAttribute('aria-busy', 'true');
      expect(stageCard).toHaveTextContent('资产权限矩阵-v3.xlsx');
      expect(stageCard).toHaveTextContent('62%');
      expect(stageCard).toHaveTextContent('正在整行切块并复写表头');
    });
  });

  describe('M15-FE-003: Immersive First-Launch Welcome & Empty Readiness Checklist (Screen O)', () => {
    it('renders FirstLaunchWelcome with Volcengine Seed-ASR recommendation and production guard', () => {
      const onConfigure = vi.fn();
      const onImport = vi.fn();
      const onDismiss = vi.fn();

      render(
        <FirstLaunchWelcome
          isProduction
          audioReady
          audioDeviceHint="Realtek Audio"
          onConfigureModels={onConfigure}
          onImportDocs={onImport}
          onCheckAudio={vi.fn()}
          onUseDemoMode={vi.fn()}
          onDismiss={onDismiss}
        />,
      );

      expect(screen.getByTitle(/豆包 Seed-ASR/)).toBeInTheDocument();
      expect(screen.getByTitle(/Realtek Audio/)).toBeInTheDocument();
      expect(screen.queryByTestId('onboarding-demo-btn')).not.toBeInTheDocument();

      fireEvent.click(screen.getByTestId('first-launch-import-kb-btn'));
      expect(onImport).toHaveBeenCalledWith(true);

      fireEvent.click(screen.getByTestId('onboarding-later-btn'));
      expect(onDismiss).toHaveBeenCalledWith(true);

      fireEvent.click(screen.getByTestId('onboarding-configure-btn'));
      expect(onConfigure).toHaveBeenCalledWith(true);
    });

    it('suppresses chained 6-page ProductTourModal after dismissing FirstLaunchWelcome while preserving version-upgrade tour (OD-026)', async () => {
      vi.spyOn(useConnectionStore.getState(), 'initialize').mockResolvedValue(undefined);
      useSettingsStore.setState({
        settings: structuredClone(DEFAULT_APP_SETTINGS),
        hasLoadedSettings: true,
        loading: false,
        audioDevices: {
          outputs: [
            {
              id: 'mock-out',
              name: 'Mock Out',
              is_default: true,
              is_loopback: true,
              sample_rate: 48000,
              channels: 2,
            },
          ],
          inputs: [],
          backend: 'mock',
          is_mock: true,
        },
      });

      render(<App />);

      // First-launch welcome appears immediately with no product tour behind it
      // and matches Figma Screen O1 sidebar badges & top titlebar caption
      expect(screen.getByTestId('first-launch-welcome')).toBeInTheDocument();
      expect(screen.getByTestId('sidebar-badge-welcome')).toHaveTextContent('欢迎');
      expect(screen.getByTestId('sidebar-badge-settings-pending')).toHaveTextContent('待配');
      expect(screen.getByTestId('first-launch-titlebar-label')).toHaveTextContent(
        '首次启动引导 · Meeting Copilot v1.15.3',
      );
      expect(screen.queryByTestId('product-tour-modal')).not.toBeInTheDocument();

      // Dismiss welcome -> enters meeting workspace WITHOUT chaining into ProductTourModal
      fireEvent.click(screen.getByTestId('onboarding-demo-btn'));

      await waitFor(() => {
        expect(screen.queryByTestId('first-launch-welcome')).not.toBeInTheDocument();
      });
      expect(screen.queryByTestId('product-tour-modal')).not.toBeInTheDocument();
      expect(useThemeStore.getState().tourSeenVersion).toBe('1.15.3');

      // Future version upgrade still triggers auto product tour (Decision 11 §3.2 preserved)
      expect(shouldAutoShowProductTour('2.0.0', useThemeStore.getState().tourSeenVersion)).toBe(
        true,
      );

      // Screen O3 gentle readiness checklist renders in idle empty meeting workbench,
      // and mock audio devices are NOT falsely counted as ready (Anti-Fake)
      const checklist = screen.getByTestId('meeting-readiness-checklist');
      expect(checklist).toBeInTheDocument();
      expect(checklist).toHaveTextContent('已完成 0 / 3');
      expect(checklist).toHaveTextContent('未导入亦可正常开会');
      expect(screen.getByTestId('readiness-try-demo-btn')).toHaveTextContent('试听模拟会议（DEV）');

      // User can dismiss readiness checklist cleanly
      fireEvent.click(screen.getByTestId('meeting-readiness-dismiss-btn'));
      expect(screen.queryByTestId('meeting-readiness-checklist')).not.toBeInTheDocument();
      expect(useThemeStore.getState().readinessChecklistDismissed).toBe(true);
    });

    it('allows already-configured users to open Screen O FirstLaunchWelcome via F1 Help Center without mutating onboarding flags', async () => {
      vi.spyOn(useConnectionStore.getState(), 'initialize').mockResolvedValue(undefined);
      useThemeStore.getState().setOnboardingDismissed(true);
      useThemeStore.getState().setTourSeenVersion('1.15.3');
      useSettingsStore.setState({
        settings: {
          ...structuredClone(DEFAULT_APP_SETTINGS),
          asr: { ...DEFAULT_APP_SETTINGS.asr, provider: 'volcengine' },
        },
        hasLoadedSettings: true,
        loading: false,
      });
      useKbStore.setState({
        kbs: [
          {
            id: 'kb-1',
            name: '风控引擎 PRD',
            description: '',
            enabled: true,
            doc_count: 5,
            chunk_count: 42,
            embedding_provider: 'dashscope',
            embedding_model: 'text-embedding-v3',
            embedding_dim: 1024,
            needs_reindex: false,
            created_at: '2026-12-06T00:00:00Z',
            updated_at: '2026-12-06T00:00:00Z',
          },
        ],
      });

      render(<App />);
      // Already-configured users also see the welcome page on startup in preview mode
      expect(screen.getByTestId('first-launch-welcome')).toBeInTheDocument();
      fireEvent.click(screen.getByTestId('onboarding-later-btn'));
      await waitFor(() => {
        expect(screen.queryByTestId('first-launch-welcome')).not.toBeInTheDocument();
      });

      fireEvent.keyDown(window, { key: 'F1' });
      fireEvent.click(await screen.findByTestId('help-browse'));
      const openWelcomeBtn = await screen.findByTestId('help-open-welcome-btn');
      fireEvent.click(openWelcomeBtn);

      const welcome = await screen.findByTestId('first-launch-welcome');
      expect(welcome).toHaveTextContent('已配置模型');
      expect(welcome).toHaveTextContent('已导入 5 篇文档');
      expect(screen.getByTestId('onboarding-modal')).toHaveTextContent('当前为手动重看模式');

      fireEvent.click(screen.getByTestId('onboarding-later-btn'));
      await waitFor(() => {
        expect(screen.queryByTestId('first-launch-welcome')).not.toBeInTheDocument();
      });
      expect(useThemeStore.getState().onboardingDismissed).toBe(true);
      expect(useThemeStore.getState().tourSeenVersion).toBe('1.15.3');
    });
  });
});
