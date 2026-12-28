import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { McpSettingsPanel } from '../src/components/settings/McpSettingsPanel';
import { SettingsPage } from '../src/pages/SettingsPage';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { CopilotBridgeApi, McpConfigInfo, McpProbeResult } from '../src/types/bridge';

const MOCK_CONFIG: McpConfigInfo = {
  mode: 'packaged',
  command: 'C:\\Apps\\Meeting Copilot\\resources\\meeting-copilot-mcp.cmd',
  args: [],
  cwd: 'C:\\Apps\\Meeting Copilot\\resources',
  dataDir: 'C:\\Users\\demo\\AppData\\Roaming\\Meeting Copilot\\data',
  dbPath: 'C:\\Users\\demo\\AppData\\Roaming\\Meeting Copilot\\data\\meeting_copilot.db',
  dbExists: true,
  dbReadable: true,
  launcherPath: 'C:\\Apps\\Meeting Copilot\\resources\\meeting-copilot-mcp.cmd',
  launcherExists: true,
  docsPath: 'docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md',
  serverMeta: {
    name: 'meeting-copilot-mcp',
    version: '1.0.0',
    protocolVersion: '2025-06-18',
  },
  configSnippets: {
    claudeDesktop: '{"mcpServers":{"meeting-copilot":{"command":"C:\\\\Apps\\\\Meeting Copilot\\\\resources\\\\meeting-copilot-mcp.cmd"}}}',
    cursor: '{"mcpServers":{"meeting-copilot":{"command":"cursor-snippet"}}}',
    deepseekHarness: '- insert:\n    - id: mcp-meeting-copilot',
  },
};

const MOCK_SUCCESS_PROBE: McpProbeResult = {
  ok: true,
  checkedAt: 1735000000000,
  durationMs: 120,
  mode: 'packaged',
  command: MOCK_CONFIG.command,
  dbPath: MOCK_CONFIG.dbPath,
  serverInfo: {
    name: 'meeting-copilot-mcp',
    version: '1.0.0',
  },
  protocolVersion: '2025-06-18',
  tools: [
    { name: 'list_meetings', description: 'List local meetings (newest first).' },
    { name: 'get_transcript', description: 'Get transcript utterances.' },
  ],
  toolCount: 2,
  steps: [
    { id: 'spawn', label: '启动 MCP 子进程', state: 'ok', durationMs: 25 },
    { id: 'initialize', label: '协议握手 initialize', state: 'ok', durationMs: 40 },
    { id: 'tools_list', label: '读取工具列表 tools/list', state: 'ok', durationMs: 35 },
    { id: 'close', label: '关闭并清理子进程', state: 'ok', durationMs: 20 },
  ],
};

function makeBridge(overrides: Partial<CopilotBridgeApi> = {}): CopilotBridgeApi {
  return {
    getBackendConnection: vi.fn(),
    getAppStatus: vi.fn(),
    getSecretStatus: vi.fn(),
    saveSecrets: vi.fn(),
    clearSecret: vi.fn(),
    restartBackend: vi.fn(),
    onBackendStatusChange: vi.fn(() => () => undefined),
    getMcpConfigInfo: vi.fn(async () => MOCK_CONFIG),
    testMcpConnection: vi.fn(async () => MOCK_SUCCESS_PROBE),
    ...overrides,
  };
}

describe('McpSettingsPanel & SettingsPage MCP category', () => {
  const originalBridge = window.copilotBridge;

  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      connection: null,
      appStatus: null,
      wsState: 'disconnected',
      serverStatus: null,
      apiClient: null,
      wsClient: null,
    });
  });

  afterEach(() => {
    window.copilotBridge = originalBridge;
  });

  it('shows MCP category as 7th nav item and renders auto_explain switch default off in explain panel', () => {
    window.copilotBridge = makeBridge();
    render(<SettingsPage />);

    // Explain panel has auto_explain switch defaulted to false
    fireEvent.click(screen.getByTestId('settings-nav-explain'));
    const autoSwitch = screen.getByTestId('settings-auto-explain-switch');
    expect(autoSwitch).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(autoSwitch);
    expect(useSettingsStore.getState().settings.explain.auto_explain).toBe(true);

    // 7th category MCP / 智能体接入
    fireEvent.click(screen.getByTestId('settings-nav-mcp'));
    expect(screen.getByTestId('settings-panel-mcp')).toBeInTheDocument();
  });

  it('loads real config snippets, switches client tabs, runs self-check, and renders tools from tools/list', async () => {
    const testFn = vi.fn(async () => MOCK_SUCCESS_PROBE);
    window.copilotBridge = makeBridge({ testMcpConnection: testFn });

    render(<McpSettingsPanel />);

    await waitFor(() => {
      expect(screen.getByTestId('mcp-command-value')).toHaveTextContent(
        'resources\\meeting-copilot-mcp.cmd',
      );
    });

    expect(screen.getByTestId('mcp-launch-command')).toBeVisible();
    expect(screen.getByTestId('mcp-launch-command')).toHaveTextContent('meeting-copilot-mcp.cmd');
    expect(screen.getByLabelText('默认只读工具说明')).toBeVisible();
    // Built-in descriptions are distinct from the self-check response.
    expect(screen.getByTestId('mcp-tools-empty')).toBeInTheDocument();
    expect(screen.getByLabelText('默认只读工具说明').querySelectorAll('code')).toHaveLength(8);
    expect(screen.queryByTestId('mcp-probe-success-summary')).not.toBeInTheDocument();

    // Switch snippet tabs
    fireEvent.click(screen.getByRole('button', { name: '客户端配置' }));
    fireEvent.click(screen.getByTestId('mcp-snippet-tab-deepseekHarness'));
    expect(screen.getByTestId('mcp-config-snippet')).toHaveTextContent('mcp-meeting-copilot');

    // Run self-check
    fireEvent.click(screen.getByTestId('mcp-test-connection-btn'));
    await waitFor(() => {
      expect(testFn).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId('mcp-status-badge')).toHaveTextContent('本机自检通过');
    });

    expect(screen.getByTestId('mcp-probe-success-summary')).toHaveTextContent('meeting-copilot-mcp');
    expect(screen.getByTestId('mcp-probe-success-summary')).toHaveTextContent('2 个工具');
    expect(screen.getByTestId('mcp-tool-item-list_meetings')).toHaveTextContent('会议列表');
    expect(screen.getByTestId('mcp-tool-item-list_meetings')).toHaveTextContent('list_meetings');
    expect(screen.getByTestId('mcp-tool-item-get_transcript')).toHaveTextContent('逐句转写');
    expect(screen.getByTestId('mcp-tool-item-get_transcript')).toHaveTextContent('get_transcript');
  });

  it('displays clear failure reason when self-check fails', async () => {
    const failProbe: McpProbeResult = {
      ok: false,
      checkedAt: 1735000001000,
      durationMs: 30,
      mode: 'packaged',
      command: 'C:\\bad\\meeting-copilot-mcp.cmd',
      dbPath: 'C:\\data\\meeting_copilot.db',
      tools: [],
      toolCount: 0,
      errorKind: 'launcher_not_found',
      errorMessage: '找不到 MCP 启动器文件：C:\\bad\\meeting-copilot-mcp.cmd',
      steps: [
        {
          id: 'spawn',
          label: '启动 MCP 子进程',
          state: 'error',
          durationMs: 5,
          detail: '找不到启动器',
        },
      ],
    };
    window.copilotBridge = makeBridge({
      testMcpConnection: vi.fn(async () => failProbe),
    });

    render(<McpSettingsPanel />);
    fireEvent.click(screen.getByTestId('mcp-test-connection-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('mcp-probe-error')).toBeInTheDocument();
    });
    expect(screen.getByTestId('mcp-probe-error')).toHaveTextContent('找不到 MCP 启动器文件');
    expect(screen.getByTestId('mcp-status-badge')).toHaveTextContent('找不到启动器');
  });
});
