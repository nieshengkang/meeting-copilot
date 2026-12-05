import { useConnectionStore } from '../stores/connectionStore';
import { useKbStore } from '../stores/kbStore';
import { useMeetingStore } from '../stores/meetingStore';
import { useSettingsStore } from '../stores/settingsStore';

export function isFigmaDemoRoute(search?: string): boolean {
  if (!import.meta.env.DEV) {
    return false;
  }
  const raw =
    search !== undefined
      ? search
      : typeof window !== 'undefined'
        ? window.location.search
        : '';
  return new URLSearchParams(raw).get('demo') === 'figma';
}

export function seedFigmaScreenADemo(): void {
  const baseSettings = useSettingsStore.getState().settings;

  useConnectionStore.setState({
    bridgeAvailable: false,
    wsState: 'connected',
    connection: {
      baseUrl: 'http://127.0.0.1:54321',
      wsUrl: 'ws://127.0.0.1:54321/api/v1/ws',
      token: 'demo-token',
      mode: 'managed',
      state: 'ready',
      version: '1.6.0',
      runtimeProfile: 'production',
      error: null,
    },
    appStatus: {
      backendReady: true,
      backendState: 'ready',
      mode: 'managed',
      runtimeProfile: 'production',
      version: '1.6.0',
      dataDir: 'local',
      encryptionAvailable: true,
      lastSecretSyncAt: Date.now(),
      lastSecretSyncError: null,
      error: null,
    },
    serverStatus: {
      state: 'listening',
      backend_ready: true,
      ws_connected: true,
      runtime_profile: 'production',
      real_audio_capture: true,
      audio_backend: 'wasapi',
      asr_provider: 'volcengine',
      diarization_backend: 'sherpa_onnx',
      output_device_name: '扬声器 (Realtek Audio)',
      source_mode: 'live',
      is_mock: false,
      audio_levels: { loopback: 0.72, mic: 0.48 },
      asr_status: { loopback: 'connected', mic: 'connected' },
      error: null,
    },
  });

  useSettingsStore.setState({
    hasLoadedSettings: true,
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
            name: '千问 Plus',
            provider: 'qwen',
            base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            model: 'qwen-plus',
            has_api_key: true,
          },
        ],
      },
      embedding: {
        ...baseSettings.embedding,
        provider: 'qwen',
        model: 'text-embedding-v4',
        has_api_key: true,
      },
      explain: {
        ...baseSettings.explain,
        verbosity: 'standard',
      },
    },
  });

  useKbStore.setState({
    kbs: [
      {
        id: 'kb_risk',
        name: '订单风控需求库',
        description: 'V2.1 - V2.3 风控引擎 PRD',
        enabled: true,
        doc_count: 14,
        chunk_count: 86,
        embedding_provider: 'qwen',
        embedding_model: 'text-embedding-v4',
        embedding_dim: 1024,
        needs_reindex: false,
        created_at: '',
        updated_at: '',
      },
      {
        id: 'kb_payment',
        name: '核心支付链路规范',
        description: '超时降级与白名单 SLA 文档',
        enabled: true,
        doc_count: 9,
        chunk_count: 52,
        embedding_provider: 'qwen',
        embedding_model: 'text-embedding-v4',
        embedding_dim: 1024,
        needs_reindex: false,
        created_at: '',
        updated_at: '',
      },
    ],
  });

  useMeetingStore.setState({
    meetingId: 'mtg_figma_demo',
    hydratedMeetingId: 'mtg_figma_demo',
    meetingTitle: '风控引擎 V2.3 需求评审',
    selectedKbIds: ['kb_risk', 'kb_payment'],
    kbScopeInitialized: true,
    meetingState: 'listening',
    elapsedMs: 18 * 60_000 + 42_000,
    lastStatusAtMs: null,
    sourceMode: 'live',
    isMock: false,
    micEnabled: true,
    audioLevels: { loopback: 0.72, mic: 0.48 },
    asrStatus: { loopback: 'connected', mic: 'connected' },
    utterances: [
      {
        utterance_id: 'utt_demo_1',
        meeting_id: 'mtg_figma_demo',
        speaker_id: 'spk_zhang',
        speaker_name: '张工 · 架构师',
        speaker_color: '#14B8A6',
        channel: 'loopback',
        text: '这次灰度放量我们打算先切 10% 的商户流量，核心是校验新风控规则的超时兜底逻辑。',
        start_ms: 18 * 60_000 + 36_000,
        end_ms: 18 * 60_000 + 38_000,
        is_mock: false,
      },
      {
        utterance_id: 'utt_demo_2',
        meeting_id: 'mtg_figma_demo',
        speaker_id: 'spk_li',
        speaker_name: '李敏 · 产品',
        speaker_color: '#8B5CF6',
        channel: 'loopback',
        text: '那如果下游风控引擎超过 200ms 没返回，订单是直接放行还是走默认白名单？',
        start_ms: 18 * 60_000 + 39_000,
        end_ms: 18 * 60_000 + 40_500,
        is_mock: false,
      },
      {
        utterance_id: 'utt_demo_4',
        meeting_id: 'mtg_figma_demo',
        speaker_id: 'spk_zhang',
        speaker_name: '张工 · 架构师',
        speaker_color: '#14B8A6',
        channel: 'loopback',
        text: '白名单目前放在 Redis 集群里，单次查询 P99 控制在 8ms 以内。',
        start_ms: 18 * 60_000 + 33_000,
        end_ms: 18 * 60_000 + 35_000,
        is_mock: false,
      },
    ],
    partialsByChannel: {
      mic: {
        meeting_id: 'mtg_figma_demo',
        channel: 'mic',
        speaker_id: 'spk_self',
        speaker_name: '我',
        speaker_color: '#3370FF',
        text: '我记得上个版本 PRD 里写过降级策略，超时的情况好像是先放行再发告警...',
        start_ms: 18 * 60_000 + 41_000,
        is_mock: false,
      },
    },
    segments: [
      {
        segment_id: 'seg_demo_4',
        meeting_id: 'mtg_figma_demo',
        seq_num: 4,
        speaker_id: 'spk_multi',
        speaker_name: '多方讨论',
        speaker_color: '#14B8A6',
        start_ms: 18 * 60_000 + 36_000,
        end_ms: 18 * 60_000 + 41_000,
        raw_text:
          '这次灰度放量我们打算先切 10% 的商户流量，如果下游风控引擎超过 200ms 没返回，订单直接放行还是走默认白名单？',
        utterance_ids: ['utt_demo_1', 'utt_demo_2'],
        is_merged: false,
        status: 'done',
        explanation: {
          segment_id: 'seg_demo_4',
          verbosity: 'standard',
          content_md: '',
          sections: {
            talk: '团队正在确认风控引擎灰度切流 10% 时的超时兜底方案：若风控响应超过 200ms，需明确订单是直接放行还是按默认白名单处理。',
            logic:
              '核心是在交易转化率与风控拦截延迟之间做权衡——避免下游风控抖动拖垮下单链路，同时防止高风险订单无审计漏过。',
            relation:
              '依据历史需求文档，V2.1 规定核心支付链路超时超过 200ms 时默认降级放行，并同步触发异步审计告警。',
            questions: '1. 异步告警延迟多久？\n2. 白名单支持热更新吗？',
          },
          citations: [
            {
              citation_index: 1,
              chunk_id: 'chk_demo_32',
              doc_id: 'doc_demo_v21',
              kb_id: 'kb_risk',
              doc_name: '订单风控需求_v2.1.docx',
              version: 'v2.1',
              heading_path: '§3.2 降级策略',
              snippet: '核心支付链路风控超时超过 200ms 时默认降级放行，并同步触发异步审计告警。',
              score: 0.96,
            },
          ],
          model: 'qwen-plus',
          provider: 'qwen',
          used_fallback: false,
          is_mock: false,
          latency_ms: 380,
          feedback: 0,
        },
      },
      {
        segment_id: 'seg_demo_3',
        meeting_id: 'mtg_figma_demo',
        seq_num: 3,
        speaker_id: 'spk_zhang',
        speaker_name: '张工 · 架构师',
        speaker_color: '#14B8A6',
        start_ms: 18 * 60_000 + 31_000,
        end_ms: 18 * 60_000 + 31_000,
        raw_text: '白名单目前放在 Redis 集群里，单次查询 P99 控制在 8ms 以内。',
        utterance_ids: ['utt_demo_4'],
        is_merged: false,
        status: 'done',
        explanation: {
          segment_id: 'seg_demo_3',
          verbosity: 'concise',
          content_md: '',
          sections: {
            talk: '灰度方案拟按商户维度切分 10% 流量，白名单查询走 Redis 集群（P99 ≤ 8ms），不影响主库压力。',
            logic: '',
            relation: '',
            questions: '',
          },
          citations: [],
          model: 'qwen-plus',
          provider: 'qwen',
          used_fallback: false,
          is_mock: false,
          latency_ms: 290,
          feedback: 0,
        },
      },
    ],
    qas: [
      {
        ask_id: 'ask_demo_1',
        meeting_id: 'mtg_figma_demo',
        question: 'V2.1 里白名单有上限吗？',
        answer_md:
          '依据 V2.1 需求文档，商户白名单上限为 500 条，支持运营后台热更新，无需重启服务。',
        status: 'done',
        is_mock: false,
        citations: [
          {
            citation_index: 1,
            chunk_id: 'chk_demo_41',
            doc_id: 'doc_demo_v21',
            kb_id: 'kb_risk',
            doc_name: '订单风控需求_v2.1.docx',
            version: 'v2.1',
            heading_path: '§4.1',
            snippet:
              '4.1 白名单配置：单租户最多维护 500 个豁免商户 ID，修改后 5 秒内同步至各风控节点缓存。',
            score: 0.95,
          },
        ],
      },
    ],
  });
}
