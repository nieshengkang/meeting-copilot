// M21-FE-007 — 明确云端数据发送范围（Wave 21 工作组 E）
// 覆盖：首次监听前 / 首次导入前的逐项数据发送说明；云端、本地、混合、自定义地址的动态目标；
// 热词不传文档正文的边界；本地保存 ≠ 本地处理；界面不含 URL 凭据；不新增持久化同意。
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { HelpCenterModal } from '../src/components/help/HelpCenterModal';
import { PrivacyConsentModal } from '../src/components/meeting/PrivacyConsentModal';
import { KnowledgeBasePage } from '../src/pages/KnowledgeBasePage';
import { SettingsPage } from '../src/pages/SettingsPage';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import {
  DEFAULT_APP_SETTINGS,
  type AppSettings,
  type KnowledgeBaseListResponse,
  type LlmProfile,
} from '../src/types/contract';
import type { LocalCoreApiClient } from '../src/services/apiClient';

const QWEN_PROFILE: LlmProfile = {
  id: 'qwen-main',
  name: '通义千问 Plus',
  provider: 'qwen',
  base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
  model: 'qwen-plus',
  has_api_key: true,
};

function makeSettings(overrides: {
  asr?: Partial<AppSettings['asr']>;
  llm?: Partial<AppSettings['llm']>;
  embedding?: Partial<AppSettings['embedding']>;
} = {}): AppSettings {
  return {
    ...DEFAULT_APP_SETTINGS,
    asr: {
      ...DEFAULT_APP_SETTINGS.asr,
      provider: 'volcengine',
      engine: 'seedasr_twopass',
      has_credentials: true,
      hotwords_enabled: true,
      ...overrides.asr,
    },
    llm: {
      ...DEFAULT_APP_SETTINGS.llm,
      primary_profile_id: QWEN_PROFILE.id,
      profiles: [QWEN_PROFILE],
      ...overrides.llm,
    },
    embedding: {
      ...DEFAULT_APP_SETTINGS.embedding,
      provider: 'qwen',
      base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
      model: 'text-embedding-v4',
      has_api_key: true,
      ...overrides.embedding,
    },
  };
}

const CLOUD_SETTINGS = makeSettings();
const LOCAL_SETTINGS = makeSettings({
  asr: { provider: 'mock', has_credentials: false },
  llm: {
    primary_profile_id: 'ollama-local',
    profiles: [
      {
        id: 'ollama-local',
        name: 'Ollama 本地模型',
        provider: 'ollama',
        base_url: 'http://127.0.0.1:11434/v1',
        model: 'qwen2.5:7b',
        has_api_key: false,
      },
    ],
  },
  embedding: {
    provider: 'ollama',
    base_url: 'http://127.0.0.1:11434/v1',
    model: 'bge-m3',
    has_api_key: false,
  },
});
const MIXED_SETTINGS = makeSettings({
  llm: {
    primary_profile_id: 'ollama-local',
    profiles: [
      {
        id: 'ollama-local',
        name: 'Ollama 本地模型',
        provider: 'ollama',
        base_url: 'http://127.0.0.1:11434/v1',
        model: 'qwen2.5:7b',
        has_api_key: false,
      },
    ],
  },
});
const CUSTOM_SETTINGS = makeSettings({
  llm: {
    primary_profile_id: 'custom-llm',
    profiles: [
      {
        id: 'custom-llm',
        name: '公司网关',
        provider: 'openai_compatible',
        base_url: 'https://llm.corp.example:8443/v1',
        model: 'corp-model',
        has_api_key: true,
      },
    ],
  },
  embedding: {
    provider: 'openai_compatible',
    base_url: 'http://10.20.30.40:9000/v1',
    model: 'corp-embed',
    has_api_key: true,
  },
});

function makeKbList(embeddingProvider = 'qwen', embeddingModel = 'text-embedding-v4'): KnowledgeBaseListResponse {
  return {
    items: [
      {
        id: 'kb-synthetic',
        name: '合成知识库',
        description: '',
        enabled: true,
        doc_count: 0,
        chunk_count: 0,
        embedding_provider: embeddingProvider,
        embedding_model: embeddingModel,
        embedding_dim: 1024,
        needs_reindex: false,
        created_at: '2026-12-22T09:00:00Z',
        updated_at: '2026-12-22T09:00:00Z',
      },
    ],
    active_embedding: {
      provider: embeddingProvider,
      model: embeddingModel,
      is_mock: embeddingProvider === 'mock',
    },
  };
}

function makeKbApi(): LocalCoreApiClient {
  return {
    listKnowledgeBases: vi.fn(async () => makeKbList()),
    listKbDocuments: vi.fn(async () => []),
    listKbTerms: vi.fn(async () => ({ kb_id: 'kb-synthetic', items: [] })),
    uploadKbDocument: vi.fn(async () => ({ id: 'doc-synthetic' })),
  } as unknown as LocalCoreApiClient;
}

beforeEach(() => {
  window.localStorage.clear();
  useSettingsStore.getState().reset();
  useKbStore.getState().reset();
  useConnectionStore.setState({ apiClient: null });
});

describe('M21-FE-007 首次监听前的数据发送范围（PrivacyConsentModal）', () => {
  it('逐项列出 8 类发送内容，并明确本地保存不等于本地处理', () => {
    useSettingsStore.setState({ settings: CLOUD_SETTINGS });
    render(<PrivacyConsentModal open onConfirm={() => {}} onCancel={() => {}} />);
    const modal = screen.getByTestId('privacy-consent-modal');
    const scope = within(modal).getByTestId('privacy-consent-data-scope');

    for (const id of [
      'audio-stream',
      'hotwords',
      'retrieval-query',
      'document-chunks',
      'questions',
      'evidence',
      'transcript-stage-summary',
      'term-extraction',
    ]) {
      expect(within(scope).getByTestId(`privacy-send-scope-${id}`)).toBeInTheDocument();
    }
    expect(within(scope).getByText('音频流')).toBeInTheDocument();
    expect(within(scope).getByText('热词')).toBeInTheDocument();
    expect(within(scope).getByText('文档分块')).toBeInTheDocument();
    expect(within(scope).getByText('问题')).toBeInTheDocument();
    expect(within(scope).getByText('证据')).toBeInTheDocument();
    expect(within(scope).getByText('转写 / 阶段摘要')).toBeInTheDocument();
    expect(within(scope).getByText('术语抽取')).toBeInTheDocument();

    expect(within(scope).getByText(/16 kHz \/ 16 bit \/ 单声道 PCM、40 ms 帧/)).toBeInTheDocument();
    expect(within(scope).getByText(/最近 3 段原文/)).toBeInTheDocument();
    expect(within(scope).getByText(/更早段摘要/)).toBeInTheDocument();
    expect(within(scope).getByText(/文档名、版本、章节路径、原文摘录/)).toBeInTheDocument();
    expect(within(scope).getByTestId('privacy-send-scope-retrieval-query')).toHaveTextContent('划词选中内容');
    expect(within(scope).getByTestId('privacy-send-scope-questions')).toHaveTextContent('划词选中内容');
    expect(within(scope).getByText(/文档分块摘录/)).toBeInTheDocument();
    expect(within(modal).getByText(/本地保存不等于本地处理/)).toBeInTheDocument();
  });

  it('旧版误导文案已移除：不再承诺“仅本机处理”或“只发送识别片段”', () => {
    useSettingsStore.setState({ settings: CLOUD_SETTINGS });
    render(<PrivacyConsentModal open onConfirm={() => {}} onCancel={() => {}} />);
    const modal = screen.getByTestId('privacy-consent-modal');
    expect(within(modal).queryByText(/仅本机处理/)).not.toBeInTheDocument();
    expect(within(modal).queryByText(/仅向您主动配置的云端识别与大模型发送识别片段/)).not.toBeInTheDocument();
    // 保留真实承诺：默认不保存原始音频
    expect(within(modal).getByText(/默认不保存原始音频/)).toBeInTheDocument();
  });

  it('云端配置：三个服务目标都显示云端与主机；热词开启时注明不发送文档正文', () => {
    useSettingsStore.setState({ settings: CLOUD_SETTINGS });
    render(<PrivacyConsentModal open onConfirm={() => {}} onCancel={() => {}} />);
    expect(screen.getByTestId('privacy-target-asr')).toHaveTextContent(/云端/);
    expect(screen.getByTestId('privacy-target-asr')).toHaveTextContent(/火山引擎豆包/);
    expect(screen.getByTestId('privacy-target-llm')).toHaveTextContent(/云端/);
    expect(screen.getByTestId('privacy-target-llm')).toHaveTextContent(/dashscope\.aliyuncs\.com/);
    expect(screen.getByTestId('privacy-target-embedding')).toHaveTextContent(/云端/);
    expect(screen.getByTestId('privacy-config-kind')).toHaveTextContent(/云端/);
    expect(screen.getByTestId('privacy-send-scope-hotwords')).toHaveTextContent(/热词增强已开启/);
    expect(screen.getByTestId('privacy-send-scope-hotwords')).toHaveTextContent(/不发送文档正文/);
  });

  it('本地配置：Ollama 地址显示本机服务 127.0.0.1；热词关闭时不发送热词', () => {
    useSettingsStore.setState({ settings: { ...LOCAL_SETTINGS, asr: { ...LOCAL_SETTINGS.asr, hotwords_enabled: false } } });
    render(<PrivacyConsentModal open onConfirm={() => {}} onCancel={() => {}} />);
    expect(screen.getByTestId('privacy-target-llm')).toHaveTextContent(/本机服务/);
    expect(screen.getByTestId('privacy-target-llm')).toHaveTextContent(/127\.0\.0\.1/);
    expect(screen.getByTestId('privacy-target-embedding')).toHaveTextContent(/本机服务/);
    expect(screen.getByTestId('privacy-config-kind')).toHaveTextContent(/本地/);
    expect(screen.getByTestId('privacy-send-scope-hotwords')).toHaveTextContent(/热词增强已关闭/);
  });

  it('混合配置：语音识别云端 + 解释模型本机，目标逐项分别标注', () => {
    useSettingsStore.setState({ settings: MIXED_SETTINGS });
    render(<PrivacyConsentModal open onConfirm={() => {}} onCancel={() => {}} />);
    expect(screen.getByTestId('privacy-target-asr')).toHaveTextContent(/云端/);
    expect(screen.getByTestId('privacy-target-llm')).toHaveTextContent(/本机服务/);
    expect(screen.getByTestId('privacy-target-embedding')).toHaveTextContent(/云端/);
    expect(screen.getByTestId('privacy-config-kind')).toHaveTextContent(/混合/);
  });

  it('自定义地址：显示自定义地址与主机，不出现 URL 凭据或查询串', () => {
    const withCreds = makeSettings({
      llm: {
        primary_profile_id: 'custom-llm',
        profiles: [
          {
            id: 'custom-llm',
            name: '公司网关',
            provider: 'openai_compatible',
            base_url: 'https://alice:super-secret-password@llm.corp.example:8443/v1?api_key=SECRET_TOKEN',
            model: 'corp-model',
            has_api_key: true,
          },
        ],
      },
    });
    useSettingsStore.setState({ settings: withCreds });
    render(<PrivacyConsentModal open onConfirm={() => {}} onCancel={() => {}} />);
    const target = screen.getByTestId('privacy-target-llm');
    expect(target).toHaveTextContent(/自定义地址/);
    expect(target).toHaveTextContent(/llm\.corp\.example:8443/);
    const pageText = screen.getByTestId('privacy-consent-modal').textContent ?? '';
    expect(pageText).not.toContain('super-secret-password');
    expect(pageText).not.toContain('alice:');
    expect(pageText).not.toContain('SECRET_TOKEN');
    expect(pageText).not.toContain('api_key=');
  });

  it('自定义地址（无凭据）也标为自定义地址，不冒充云端或本地', () => {
    useSettingsStore.setState({ settings: CUSTOM_SETTINGS });
    render(<PrivacyConsentModal open onConfirm={() => {}} onCancel={() => {}} />);
    expect(screen.getByTestId('privacy-target-llm')).toHaveTextContent(/自定义地址/);
    expect(screen.getByTestId('privacy-target-embedding')).toHaveTextContent(/自定义地址/);
    expect(screen.getByTestId('privacy-config-kind')).toHaveTextContent(/自定义/);
  });

  it('不新增持久化：打开隐私说明不写 localStorage', () => {
    useSettingsStore.setState({ settings: CLOUD_SETTINGS });
    render(<PrivacyConsentModal open onConfirm={() => {}} onCancel={() => {}} />);
    expect(window.localStorage.length).toBe(0);
  });
});

describe('M21-FE-007 首次导入前的数据发送说明（KnowledgeBasePage / DocumentManagerTab）', () => {
  it('未开会直接进入知识库页：导入前可见说明，点击上传先出说明且未点文件选择器', async () => {
    useSettingsStore.setState({ settings: CLOUD_SETTINGS });
    useConnectionStore.setState({ apiClient: makeKbApi() });
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click');
    render(<KnowledgeBasePage />);
    await screen.findByTestId('kb-import-scope-card');
    expect(screen.getByTestId('kb-import-scope-card')).toHaveTextContent(/文档分块/);
    expect(screen.getByTestId('kb-import-scope-card')).toHaveTextContent(/术语抽取/);

    fireEvent.click(screen.getByTestId('kb-upload-btn'));
    const notice = await screen.findByTestId('kb-import-scope-notice');
    expect(notice).toHaveTextContent(/文档分块/);
    expect(notice).toHaveTextContent(/当前向量模型/);
    expect(notice).toHaveTextContent(/不发送文档正文/);
    expect(notice).toHaveTextContent(/dashscope\.aliyuncs\.com/);
    expect(clickSpy).not.toHaveBeenCalled();

    fireEvent.click(within(notice).getByTestId('kb-import-scope-confirm'));
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('kb-import-scope-notice')).not.toBeInTheDocument();

    // 同一次页面会话已确认，第二次直接选择文件
    fireEvent.click(screen.getByTestId('kb-upload-btn'));
    expect(screen.queryByTestId('kb-import-scope-notice')).not.toBeInTheDocument();
    expect(clickSpy).toHaveBeenCalledTimes(2);
  });

  it('取消首次导入说明不进入选择文件；再次点击仍会提示', async () => {
    useSettingsStore.setState({ settings: CLOUD_SETTINGS });
    useConnectionStore.setState({ apiClient: makeKbApi() });
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click');
    render(<KnowledgeBasePage />);
    await screen.findByTestId('kb-import-scope-card');

    fireEvent.click(screen.getByTestId('kb-upload-btn'));
    const notice = await screen.findByTestId('kb-import-scope-notice');
    fireEvent.click(within(notice).getByTestId('kb-import-scope-cancel'));
    expect(screen.queryByTestId('kb-import-scope-notice')).not.toBeInTheDocument();
    expect(clickSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId('kb-upload-btn'));
    expect(await screen.findByTestId('kb-import-scope-notice')).toBeInTheDocument();
  });

  it('拖拽悬停时先看到发送说明；说明与当前 Embedding 配置一致（本地）', async () => {
    useSettingsStore.setState({ settings: LOCAL_SETTINGS });
    useConnectionStore.setState({ apiClient: makeKbApi() });
    render(<KnowledgeBasePage />);
    await screen.findByTestId('kb-import-scope-card');
    expect(screen.getByTestId('kb-import-scope-card')).toHaveTextContent(/本机服务/);

    const workspace = screen.getByTestId('kb-workspace-dropzone');
    fireEvent.dragEnter(workspace, { dataTransfer: { types: ['Files'], files: [] } });
    const overlay = screen.getByTestId('kb-drag-overlay');
    expect(overlay).toHaveTextContent(/文档分块/);
    expect(overlay).toHaveTextContent(/127\.0\.0\.1/);
  });

  it('导入说明不写 localStorage、不新增同意开关；换页重新出现（无持久化）', async () => {
    useSettingsStore.setState({ settings: CLOUD_SETTINGS });
    useConnectionStore.setState({ apiClient: makeKbApi() });
    const first = render(<KnowledgeBasePage />);
    await screen.findByTestId('kb-import-scope-card');
    fireEvent.click(screen.getByTestId('kb-upload-btn'));
    await screen.findByTestId('kb-import-scope-notice');
    expect(window.localStorage.length).toBe(0);
    first.unmount();

    render(<KnowledgeBasePage />);
    await screen.findByTestId('kb-import-scope-card');
    fireEvent.click(screen.getByTestId('kb-upload-btn'));
    expect(await screen.findByTestId('kb-import-scope-notice')).toBeInTheDocument();
  });
});

describe('M21-FE-007 设置页与帮助中心的完整发送范围', () => {
  it('系统设置 → 系统诊断与安全：数据发送范围卡片逐项列出并显示当前目标（云端）', async () => {
    useSettingsStore.setState({ settings: CLOUD_SETTINGS });
    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    const card = await screen.findByTestId('settings-data-send-scope');
    expect(card).toHaveTextContent('数据发送范围');
    for (const label of ['音频流', '热词', '文档分块', '问题', '证据', '转写 / 阶段摘要', '术语抽取']) {
      expect(card).toHaveTextContent(label);
    }
    expect(within(card).getByTestId('settings-target-asr')).toHaveTextContent(/云端/);
    expect(within(card).getByTestId('settings-target-llm')).toHaveTextContent(/云端/);
    expect(within(card).getByTestId('settings-target-embedding')).toHaveTextContent(/云端/);
  });

  it('帮助中心 → 隐私与安全：显示完整数据发送范围与当前配置目标', () => {
    useSettingsStore.setState({ settings: MIXED_SETTINGS });
    render(
      <HelpCenterModal
        open
        appVersion="1.12.2"
        onOpenChange={() => {}}
        onReplayTour={() => {}}
      />,
    );
    fireEvent.click(screen.getByTestId('help-tab-privacy'));
    const panel = screen.getByTestId('help-privacy-data-scope');
    expect(panel).toHaveTextContent('数据发送范围');
    expect(panel).toHaveTextContent('音频流');
    expect(panel).toHaveTextContent('术语抽取');
    expect(panel).toHaveTextContent(/本地保存不等于本地处理/);
    expect(within(panel).getByTestId('help-target-llm')).toHaveTextContent(/本机服务/);
  });
});
