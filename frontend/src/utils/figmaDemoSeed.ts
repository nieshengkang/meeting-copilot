import type { LocalCoreApiClient } from '../services/apiClient';
import { useConnectionStore } from '../stores/connectionStore';
import { useKbStore } from '../stores/kbStore';
import { useMeetingStore } from '../stores/meetingStore';
import { connectivityKey, useSettingsStore } from '../stores/settingsStore';
import {
  DEFAULT_APP_SETTINGS,
  type KbDocumentPreviewResponse,
  type KbDocumentSummary,
  type KbTermItem,
  type KnowledgeBaseSummary,
} from '../types/contract';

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

const DEMO_KBS: KnowledgeBaseSummary[] = [
  {
    id: 'default',
    name: '默认需求知识库',
    description: 'V2.1 - V2.3 风控引擎 PRD 与规则矩阵',
    enabled: true,
    doc_count: 12,
    chunk_count: 386,
    embedding_provider: 'qwen',
    embedding_model: 'text-embedding-v3',
    embedding_dim: 1024,
    needs_reindex: false,
    created_at: '2026-12-01T09:00:00Z',
    updated_at: '2026-12-04T14:00:00Z',
  },
  {
    id: 'kb_risk',
    name: '风控与合规规范',
    description: '审计告警、降级放行与熔断 SLA',
    enabled: true,
    doc_count: 6,
    chunk_count: 194,
    embedding_provider: 'qwen',
    embedding_model: 'text-embedding-v3',
    embedding_dim: 1024,
    needs_reindex: false,
    created_at: '2026-11-28T09:00:00Z',
    updated_at: '2026-12-03T16:00:00Z',
  },
  {
    id: 'kb_payment',
    name: '支付核心架构库',
    description: 'Redis 白名单集群与灰度切流架构设计',
    enabled: true,
    doc_count: 4,
    chunk_count: 128,
    embedding_provider: 'qwen',
    embedding_model: 'text-embedding-v3',
    embedding_dim: 1024,
    needs_reindex: false,
    created_at: '2026-11-25T09:00:00Z',
    updated_at: '2026-12-02T11:00:00Z',
  },
];

const DEMO_DOCS: KbDocumentSummary[] = [
  {
    id: 'doc_1',
    kb_id: 'default',
    filename: '订单风控需求_v2.1.docx',
    version: 'v2.1',
    file_ext: '.docx',
    file_size: Math.round(1.2 * 1024 * 1024),
    status: 'ready',
    error_message: '',
    chunk_count: 48,
    enabled: true,
    created_at: '2026-12-03T10:00:00Z',
    updated_at: '2026-12-03T10:00:00Z',
  },
  {
    id: 'doc_2',
    kb_id: 'default',
    filename: '风控规则矩阵_v2.3.xlsx',
    version: 'v2.3',
    file_ext: '.xlsx',
    file_size: Math.round(2.4 * 1024 * 1024),
    status: 'ready',
    error_message: '',
    chunk_count: 64,
    enabled: true,
    created_at: '2026-12-04T11:00:00Z',
    updated_at: '2026-12-04T11:00:00Z',
  },
  {
    id: 'doc_3',
    kb_id: 'default',
    filename: '支付降级应急预案.pdf',
    version: '',
    file_ext: '.pdf',
    file_size: Math.round(1.8 * 1024 * 1024),
    status: 'ready',
    error_message: '',
    chunk_count: 32,
    enabled: true,
    created_at: '2026-12-02T09:30:00Z',
    updated_at: '2026-12-02T09:30:00Z',
  },
  {
    id: 'doc_4',
    kb_id: 'default',
    filename: '灰度切流架构设计.md',
    version: '',
    file_ext: '.md',
    file_size: 28 * 1024,
    status: 'ready',
    error_message: '',
    chunk_count: 19,
    enabled: true,
    created_at: '2026-11-30T15:00:00Z',
    updated_at: '2026-11-30T15:00:00Z',
  },
  {
    id: 'doc_5',
    kb_id: 'default',
    filename: '历史商户白名单样例.csv',
    version: '',
    file_ext: '.csv',
    file_size: 84 * 1024,
    status: 'ready',
    error_message: '',
    chunk_count: 12,
    enabled: false,
    created_at: '2026-11-28T18:00:00Z',
    updated_at: '2026-11-28T18:00:00Z',
  },
];

const DEMO_EXCEL_PREVIEW: KbDocumentPreviewResponse = {
  document: DEMO_DOCS[1],
  content_md:
    '## 灰度策略\n\n| 场景 | 超时阈值 | 兜底动作 |\n| --- | --- | --- |\n| 核心下单 | 200ms | 降级放行 + 异步告警 |\n| 大额转账 | 300ms | 拦截转人工复核 |\n| 白名单商户 | 150ms | 直接放行（免审） |',
  chunks: [
    {
      id: 'chk_excel_12',
      chunk_index: 11,
      heading_path: '灰度策略 > 超时降级',
      content:
        '| 场景 | 超时阈值 | 兜底动作 |\n| --- | --- | --- |\n| 核心下单 | 200ms | 降级放行 + 异步告警 |\n| 大额转账 | 300ms | 拦截转人工复核 |\n| 白名单商户 | 150ms | 直接放行（免审） |',
      char_count: 118,
    },
    {
      id: 'chk_excel_13',
      chunk_index: 12,
      heading_path: '灰度策略 > 监控与熔断',
      content:
        '灰度放量期间，若异步审计告警积压超 10,000 条或降级放行占比超 3%，自动触发 P1 告警并暂停切流扩量。',
      char_count: 54,
    },
    {
      id: 'chk_excel_14',
      chunk_index: 13,
      heading_path: '阈值配置 > 商户分层限额',
      content:
        '| 等级 | 单笔限额 | 日累计限额 |\n| --- | --- | --- |\n| S 级白名单 | ¥500,000 | ¥5,000,000 |\n| 普通商户 | ¥50,000 | ¥500,000 |',
      char_count: 88,
    },
    {
      id: 'chk_excel_15',
      chunk_index: 14,
      heading_path: '豁免规则 > 运营热更新',
      content: '单租户最多维护 500 个豁免商户 ID，修改后 5 秒内同步至各风控节点 Redis 缓存。',
      char_count: 42,
    },
  ],
};

const DEMO_TERMS: KbTermItem[] = [
  {
    id: 'term_1',
    kb_id: 'default',
    term: '灰度切流',
    definition: '按商户维度切分 10% 线上流量验证新风控规则稳定性',
    source_chunk_id: 'chk_1',
    source_doc_id: 'doc_4',
    source_doc_name: '灰度切流架构设计.md',
    source_heading_path: '1. 切流策略',
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
  },
  {
    id: 'term_2',
    kb_id: 'default',
    term: '降级放行',
    definition: '风控响应超 200ms 不阻断下单，放行并写异步审计队列',
    source_chunk_id: 'chk_2',
    source_doc_id: 'doc_1',
    source_doc_name: '订单风控需求_v2.1.docx',
    source_heading_path: '§3.2 降级策略',
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
  },
  {
    id: 'term_3',
    kb_id: 'default',
    term: 'CAM++ 声纹',
    definition: '本地 192 维轻量说话人声纹模型，用于远端多人识别',
    source_chunk_id: null,
    source_doc_id: null,
    source_doc_name: null,
    source_heading_path: null,
    created_at: '2026-12-02T00:00:00Z',
    updated_at: '2026-12-02T00:00:00Z',
  },
  {
    id: 'term_4',
    kb_id: 'default',
    term: '白名单热更新',
    definition: '运营后台变更豁免商户后 5 秒推送 Redis 缓存无需重启',
    source_chunk_id: 'chk_4',
    source_doc_id: 'doc_2',
    source_doc_name: '风控规则矩阵_v2.3.xlsx',
    source_heading_path: '豁免规则',
    created_at: '2026-12-03T00:00:00Z',
    updated_at: '2026-12-03T00:00:00Z',
  },
];

function createFigmaDemoApiClient(): LocalCoreApiClient {
  const demoMeetings = [
    {
      id: 'mtg_demo_1',
      title: '风控引擎 V2.3 需求评审',
      status: 'ended',
      source_mode: 'live',
      started_at: new Date().toISOString(),
      ended_at: new Date().toISOString(),
      duration_s: 2538,
      speaker_count: 3,
      utterance_count: 84,
      segment_count: 6,
      has_summary: true,
    },
    {
      id: 'mtg_demo_2',
      title: '支付网关灰度排期对齐',
      status: 'ended',
      source_mode: 'live',
      started_at: new Date(Date.now() - 3 * 3600_000).toISOString(),
      ended_at: new Date(Date.now() - 2.5 * 3600_000).toISOString(),
      duration_s: 1680,
      speaker_count: 4,
      utterance_count: 52,
      segment_count: 4,
      has_summary: true,
    },
    {
      id: 'mtg_demo_3',
      title: '资产权限模型 PRD 终审',
      status: 'ended',
      source_mode: 'live',
      started_at: new Date(Date.now() - 3 * 86400_000).toISOString(),
      ended_at: new Date(Date.now() - 3 * 86400_000 + 3300_000).toISOString(),
      duration_s: 3300,
      speaker_count: 5,
      utterance_count: 112,
      segment_count: 9,
      has_summary: true,
    },
  ];

  const demoSummaryMd = [
    '## 一、核心结论与已拍板决策',
    '- **灰度切流策略**：首期按商户维度切分 10% 流量，优先校验新风控引擎在高峰期的超时兜底逻辑。',
    '- **超时降级方案**：沿用 V2.1 规范，核心下单链路风控响应超过 200ms 时默认降级放行，并同步写入异步审计告警队列。',
    '- **白名单容量确认**：Redis 集群单租户上限保持 500 条，支持运营后台热更新，单次查询 P99 延迟控制在 8ms 以内。',
    '',
    '## 二、行动待办（Action Items）',
    '- 补齐异步审计队列积压超 10,000 条时的自动熔断 P1 告警配置（张工 · 架构师 · 12-06 截止）',
    '- 更新 V2.3 PRD，补充大额转账 300ms 拦截转人工复核的前端提示文案（李敏 · 产品 · 12-05 截止）',
    '',
    '## 三、会中标疑与知识库出处溯源',
    '- 第 4 段标疑（18:36）：需在灰度上线前完成压测，确认异步审计告警的端到端延迟稳定在 5 秒以内，避免漏报高危商户。',
  ].join('\n');

  return {
    listKnowledgeBases: async () => ({
      items: DEMO_KBS,
      active_embedding: {
        provider: 'qwen',
        model: 'text-embedding-v3',
        is_mock: false,
      },
    }),
    listKbDocuments: async () => DEMO_DOCS,
    getKbDocumentPreview: async (docId: string) => {
      if (docId === 'doc_2') {
        return DEMO_EXCEL_PREVIEW;
      }
      const doc = DEMO_DOCS.find((d) => d.id === docId) ?? DEMO_DOCS[0];
      const rule = '核心支付链路风控超时超过 200ms 时默认降级放行，并同步触发异步审计告警。';
      const whitelist = '4.1 白名单配置：单租户最多维护 500 个豁免商户 ID，修改后 5 秒内同步至各风控节点缓存。';
      return {
        document: doc,
        content_md: `# ${doc.filename}\n\n${rule}${doc.id === 'doc_1' ? '\n\n' + whitelist : ''}`,
        chunks: [
          {
            id: doc.id === 'doc_1' ? 'chk_demo_32' : `chk_${doc.id}_1`,
            chunk_index: 0,
            heading_path: '§3.2 降级策略',
            content: rule,
            char_count: rule.length,
          },
          ...(doc.id === 'doc_1' ? [{
            id: 'chk_demo_41',
            chunk_index: 1,
            heading_path: '§4.1',
            content: whitelist,
            char_count: whitelist.length,
          }] : []),
        ],
      };
    },
    listKbTerms: async () => ({ kb_id: 'default', items: DEMO_TERMS }),
    searchKnowledgeBase: async (req: { query: string }) => ({
      query: req.query,
      effective_query: req.query,
      latency_ms: 28,
      is_mock: false,
      embedding_provider: 'qwen',
      embedding_model: 'text-embedding-v3',
      hits: [
        {
          chunk_id: 'chk_excel_12',
          doc_id: 'doc_1',
          kb_id: 'default',
          doc_name: '订单风控需求_v2.1.docx',
          version: 'v2.1',
          heading_path: '§3.2 降级策略',
          content: '核心支付链路风控响应超过 200ms 时默认降级放行，并同步写入异步审计告警队列供事后复核。',
          score: 0.94,
          vector_score: 0.92,
          bm25_score: 7.45,
        },
        {
          chunk_id: 'chk_excel_13',
          doc_id: 'doc_2',
          kb_id: 'default',
          doc_name: '风控规则矩阵_v2.3.xlsx',
          version: 'v2.3',
          heading_path: 'Sheet: 灰度策略 (切片 #12)',
          content: '场景：核心下单 | 超时阈值：200ms | 兜底动作：降级放行 + 异步告警（大表自动复写表头）。',
          score: 0.88,
          vector_score: 0.86,
          bm25_score: 6.12,
        },
      ],
    }),
    listMeetings: async () => ({ items: demoMeetings, total: 18 }),
    getMeetingSummary: async (meetingId: string) => ({
      meeting_id: meetingId,
      content_md: demoSummaryMd,
      model: 'qwen-plus',
      provider: 'qwen',
      is_mock: false,
      used_map_reduce: false,
      created_at: '2026-12-04T14:45:00Z',
      updated_at: '2026-12-04T14:45:00Z',
    }),
    getMeetingUtterances: async () => useMeetingStore.getState().utterances,
    getMeetingSegments: async () => useMeetingStore.getState().segments,
    getMeetingQas: async () => useMeetingStore.getState().qas,
    getSettings: async () => useSettingsStore.getState().settings,
    updateSettings: async (next: unknown) => next,
    getAudioDevices: async () => ({
      backend: 'wasapi',
      is_mock: false,
      outputs: [
        {
          id: 'default',
          name: 'Realtek Audio (WASAPI 环回)',
          is_default: true,
          is_loopback: true,
          sample_rate: 48000,
          channels: 2,
        },
      ],
      inputs: [
        {
          id: 'default',
          name: 'USB Condenser Mic',
          is_default: true,
          is_loopback: false,
          sample_rate: 48000,
          channels: 1,
        },
      ],
    }),
    listSpeakers: async () => [
      {
        id: 'spk_zhang',
        name: '张工 · 架构师',
        color: '#14B8A6',
        has_voiceprint: true,
        sample_duration_ms: 48_000,
      },
      {
        id: 'spk_li',
        name: '李敏 · 产品',
        color: '#8B5CF6',
        has_voiceprint: true,
        sample_duration_ms: 36_000,
      },
    ],
    getUsageSummary: async () => ({
      meeting: {
        meeting_id: 'mtg_figma_demo',
        asr_duration_s: 5040,
        llm_input_tokens: 34200,
        llm_output_tokens: 9600,
        embedding_tokens: 0,
        estimated_cost_cny: 1.48,
        has_mock_usage: false,
      },
      total: {
        meeting_count: 28,
        asr_duration_s: 59760,
        llm_input_tokens: 581200,
        llm_output_tokens: 195400,
        embedding_tokens: 124800,
        estimated_cost_cny: 18.38,
        has_mock_usage: false,
      },
    }),
    getUsageDaily: async () => ({
      range: '7d',
      tz_offset_minutes: 480,
      include_mock: false,
      days: [
        { date: '2026-11-30', asr_audio_s: 6200, llm_input_tokens: 72000, llm_output_tokens: 21000, embedding_tokens: 12000, estimated_cost_cny: 2.15, has_mock_usage: false },
        { date: '2026-12-01', asr_audio_s: 8800, llm_input_tokens: 94000, llm_output_tokens: 28000, embedding_tokens: 18000, estimated_cost_cny: 3.1, has_mock_usage: false },
        { date: '2026-12-02', asr_audio_s: 0, llm_input_tokens: 0, llm_output_tokens: 0, embedding_tokens: 0, estimated_cost_cny: 0, has_mock_usage: false },
        { date: '2026-12-03', asr_audio_s: 5400, llm_input_tokens: 61000, llm_output_tokens: 19000, embedding_tokens: 8000, estimated_cost_cny: 1.88, has_mock_usage: false },
        { date: '2026-12-04', asr_audio_s: 9360, llm_input_tokens: 98400, llm_output_tokens: 30000, embedding_tokens: 18200, estimated_cost_cny: 3.42, has_mock_usage: false },
        { date: '2026-12-05', asr_audio_s: 8100, llm_input_tokens: 86000, llm_output_tokens: 25000, embedding_tokens: 14000, estimated_cost_cny: 2.94, has_mock_usage: false },
        { date: '2026-12-06', asr_audio_s: 4500, llm_input_tokens: 52000, llm_output_tokens: 15000, embedding_tokens: 9000, estimated_cost_cny: 1.65, has_mock_usage: false },
      ],
    }),
    getUsageByProvider: async () => ({
      range: '30d',
      tz_offset_minutes: 480,
      include_mock: false,
      pricing_updated_at: '2026-12-11',
      total: {
        meeting_count: 28,
        asr_duration_s: 59760,
        llm_input_tokens: 581200,
        llm_output_tokens: 195400,
        embedding_tokens: 124800,
        estimated_cost_cny: 18.38,
        has_mock_usage: false,
      },
      items: [
        {
          provider: 'volcengine',
          model: 'seedasr_twopass',
          kind: 'asr',
          record_count: 24,
          audio_s: 51960,
          input_tokens: 0,
          output_tokens: 0,
          estimated_cost_cny: 14.43,
          unit_price_ref: { basis: 'provider_table', label: '¥1.00 / 小时' },
          is_mock: false,
        },
        {
          provider: 'dashscope',
          model: 'paraformer-realtime-v2',
          kind: 'asr',
          record_count: 4,
          audio_s: 7800,
          input_tokens: 0,
          output_tokens: 0,
          estimated_cost_cny: 1.86,
          unit_price_ref: { basis: 'provider_table', label: '¥0.864 / 小时' },
          is_mock: false,
        },
        {
          provider: 'qwen',
          model: 'qwen-plus',
          kind: 'llm',
          record_count: 186,
          audio_s: 0,
          input_tokens: 512000,
          output_tokens: 172200,
          estimated_cost_cny: 1.75,
          unit_price_ref: { basis: 'provider_table', label: '入 ¥0.0008 / 出 ¥0.002' },
          is_mock: false,
        },
        {
          provider: 'openai_compatible',
          model: 'deepseek-chat',
          kind: 'llm',
          record_count: 14,
          audio_s: 0,
          input_tokens: 69200,
          output_tokens: 23200,
          estimated_cost_cny: 0.25,
          unit_price_ref: { basis: 'fallback_generic', label: '入 ¥0.002 / 出 ¥0.006' },
          is_mock: false,
        },
        {
          provider: 'qwen',
          model: 'text-embedding-v3',
          kind: 'embedding',
          record_count: 22,
          audio_s: 0,
          input_tokens: 124800,
          output_tokens: 0,
          estimated_cost_cny: 0.09,
          unit_price_ref: { basis: 'provider_table', label: '¥0.0005 / 千 tok' },
          is_mock: false,
        },
      ],
    }),
  } as unknown as LocalCoreApiClient;
}

export function seedFigmaScreenADemo(): void {
  const baseSettings = useSettingsStore.getState().settings;
  const demoApiClient = createFigmaDemoApiClient();

  useConnectionStore.setState({
    bridgeAvailable: false,
    apiClient: demoApiClient,
    wsState: 'connected',
    connection: {
      baseUrl: 'http://127.0.0.1:54321',
      wsUrl: 'ws://127.0.0.1:54321/api/v1/ws',
      token: 'demo-token',
      mode: 'managed',
      state: 'ready',
      version: '1.15.3',
      runtimeProfile: 'production',
      error: null,
    },
    appStatus: {
      backendReady: true,
      backendState: 'ready',
      mode: 'managed',
      runtimeProfile: 'production',
      version: '1.15.3',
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
    connectivityResults: {
      [connectivityKey('asr')]: {
        target: 'asr',
        provider: 'volcengine',
        ok: true,
        latency_ms: 86,
        message: 'OK',
        is_mock: false,
      },
      [connectivityKey('llm', 'qwen-plus')]: {
        target: 'llm',
        provider: 'qwen',
        ok: true,
        latency_ms: 64,
        message: 'OK',
        is_mock: false,
      },
      [connectivityKey('embedding')]: {
        target: 'embedding',
        provider: 'qwen',
        ok: true,
        latency_ms: 52,
        message: 'OK',
        is_mock: false,
      },
    },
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
        model: 'text-embedding-v3',
        has_api_key: true,
      },
      explain: {
        ...baseSettings.explain,
        verbosity: 'standard',
      },
    },
  });

  useKbStore.setState({
    kbs: DEMO_KBS,
    selectedKbId: 'default',
    activeEmbedding: {
      provider: 'qwen',
      model: 'text-embedding-v3',
      is_mock: false,
    },
    documents: DEMO_DOCS,
    preview: {
      open: true,
      loading: false,
      docId: 'doc_2',
      data: DEMO_EXCEL_PREVIEW,
      highlightChunkId: null,
      error: null,
    },
  });

  useMeetingStore.setState({
    meetingId: 'mtg_figma_demo',
    hydratedMeetingId: 'mtg_figma_demo',
    meetingTitle: '风控引擎 V2.3 需求评审',
    selectedKbIds: ['default', 'kb_risk'],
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
              doc_id: 'doc_1',
              kb_id: 'default',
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
            doc_id: 'doc_1',
            kb_id: 'default',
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

/** DEV-only preview seed for Figma Screen O1 / O2 (First-Launch Welcome: models unconfigured, 0 docs, WASAPI ready) */
export function seedFigmaScreenODemo(): void {
  seedFigmaScreenADemo();
  // The welcome preview starts before a meeting, without the active demo session.
  useMeetingStore.getState().reset();
  const prevApi = useConnectionStore.getState().apiClient;
  if (prevApi) {
    const emptyKbApi = {
      ...prevApi,
      listKnowledgeBases: async () => ({
        items: [],
        active_embedding: {
          provider: 'mock',
          model: 'mock',
          is_mock: true,
        },
      }),
      listKbDocuments: async () => [],
    } as unknown as LocalCoreApiClient;
    useConnectionStore.setState({ apiClient: emptyKbApi });
  }
  useSettingsStore.setState({
    hasLoadedSettings: true,
    loading: false,
    settings: structuredClone(DEFAULT_APP_SETTINGS),
    audioDevices: {
      backend: 'wasapi',
      is_mock: false,
      outputs: [
        {
          id: 'default',
          name: 'Realtek 默认扬声器回环',
          is_default: true,
          is_loopback: true,
          sample_rate: 48000,
          channels: 2,
        },
      ],
      inputs: [
        {
          id: 'default',
          name: '麦克风',
          is_default: true,
          is_loopback: false,
          sample_rate: 48000,
          channels: 1,
        },
      ],
    },
  });
  useKbStore.setState({ kbs: [], documents: [], selectedKbId: null });
}

/** DEV-only preview seed for Figma Screen O3 (Idle empty meeting workbench with 1/3 readiness checklist) */
export function seedFigmaScreenO3Demo(): void {
  seedFigmaScreenODemo();
  const conn = useConnectionStore.getState();
  useConnectionStore.setState({
    connection: conn.connection
      ? { ...conn.connection, runtimeProfile: 'development' }
      : null,
    appStatus: conn.appStatus
      ? { ...conn.appStatus, runtimeProfile: 'development' }
      : null,
    serverStatus: conn.serverStatus
      ? { ...conn.serverStatus, runtime_profile: 'development', state: 'idle' }
      : null,
  });
  useMeetingStore.setState({
    meetingId: null,
    meetingState: 'idle',
    elapsedMs: 0,
    utterances: [],
    partialsByChannel: {},
    segments: [],
    qas: [],
    asrStatus: { loopback: 'idle', mic: 'idle' },
  });
}

/** DEV-only preview seed for Figma Screen P2 (Live meeting WASAPI/Seed-ASR handshake + streaming explain card) */
export function seedFigmaScreenP2Demo(): void {
  seedFigmaScreenADemo();
  useMeetingStore.setState({
    meetingState: 'listening',
    asrStatus: { loopback: 'connecting', mic: 'connecting' },
    segments: [
      {
        segment_id: 'seg_p2_streaming',
        meeting_id: 'mtg_figma_demo',
        seq_num: 4,
        speaker_id: 'spk_remote_a',
        speaker_name: '远端 A (产品经理)',
        speaker_color: '#14B8A6',
        start_ms: 4 * 60_000 + 18_000,
        end_ms: 4 * 60_000 + 18_000,
        raw_text: '把资产权限审批流从部门长单签改成先按金额分档，5万以上追加财务会签',
        utterance_ids: [],
        is_merged: false,
        status: 'streaming',
        explanation: {
          segment_id: 'seg_p2_streaming',
          verbosity: 'standard',
          content_md: '',
          sections: {
            talk: '产品经理希望把资产权限的审批流从“部门长单签”改成“先按金额分档，5 万以上追加财务会签”',
            logic: '',
            relation: '',
            questions: '',
          },
          citations: [],
          model: 'qwen-plus',
          provider: 'qwen',
          used_fallback: false,
          is_mock: false,
          latency_ms: 210,
          feedback: 0,
        },
      },
    ],
  });
}
