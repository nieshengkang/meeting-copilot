// @vitest-environment jsdom
/**
 * Wave 32 Batch II integration tests for `M32-INT-001` (`W32-04-02` & `W32-04-04`).
 *
 * Verifies `frontend/src/agent/McpGuide.tsx`:
 * - Frozen `McpGuideProps` interface & all prop combinations (`darkMode`, `clientConfigured`,
 *   `mcpAvailable`, `reviewPromptsEnabled`, `copyPermitted`).
 * - Separated independent boundary counts (`8` read-only tools, `2` explicit review prompts,
 *   `1` manual clipboard handoff text) and explicit non-equivalence rule.
 * - Mandatory external disclosure warnings (history/transcript/KB exposure, cloud forwarding,
 *   external model fees, irreversible reads/copies, static guide never replaces protocol verification).
 * - Honest states when `mcpAvailable=false` / `clientConfigured=false` / `reviewPromptsEnabled=false`,
 *   with zero impact on manual copy permission independence.
 * - Zero `window.copilotBridge`, storage, network, clipboard, or Node/Electron imports,
 *   and zero active launch/config-write switches.
 */

import fs from 'node:fs';
import path from 'node:path';
import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  MCP_BOUNDARY_COUNTS,
  MCP_DEFAULT_READONLY_TOOLS,
  MCP_EXPLICIT_REVIEW_PROMPTS,
  MCP_INDEPENDENCE_STATEMENT,
  McpGuide,
  type McpGuideProps,
} from '../src/agent/McpGuide';
import type { CopilotBridgeApi } from '../src/types/bridge';

const FRONTEND_ROOT = path.resolve(__dirname, '..');
const MCP_GUIDE_PATH = path.join(FRONTEND_ROOT, 'src', 'agent', 'McpGuide.tsx');

const EXPECTED_8_TOOLS = [
  'list_meetings',
  'get_meeting',
  'get_transcript',
  'get_summary',
  'search_meetings',
  'search_kb',
  'list_terms',
  'get_usage',
] as const;

const EXPECTED_2_PROMPTS = ['prepare_meeting', 'trace_requirement'] as const;

const FORBIDDEN_HANDOFF_UI_RE = /测试通过|已提交|已创建任务|已执行|已发送给 Codex/;

describe('M32-INT-001: McpGuide.tsx permission boundaries & external disclosure (W32-04-02 / W32-04-04)', () => {
  const originalBridge = window.copilotBridge;
  let bridgeAccessCount = 0;

  beforeEach(() => {
    bridgeAccessCount = 0;
    window.localStorage.clear();
    window.sessionStorage.clear();

    const trapBridge = new Proxy(
      {},
      {
        get(_target, prop) {
          bridgeAccessCount += 1;
          throw new Error(`Unexpected window.copilotBridge access: ${String(prop)}`);
        },
      },
    ) as unknown as CopilotBridgeApi;
    window.copilotBridge = trapBridge;
  });

  afterEach(() => {
    cleanup();
    window.copilotBridge = originalBridge;
    vi.restoreAllMocks();
  });

  it('separately counts and enumerates the 8 default tools, 2 explicit prompts, and 1 manual handoff boundary', () => {
    expect(MCP_BOUNDARY_COUNTS).toEqual({
      defaultTools: 8,
      reviewPrompts: 2,
      manualHandoffItems: 1,
    });
    expect(MCP_DEFAULT_READONLY_TOOLS.map((t) => t.name)).toEqual([...EXPECTED_8_TOOLS]);
    expect(MCP_EXPLICIT_REVIEW_PROMPTS.map((p) => p.name)).toEqual([...EXPECTED_2_PROMPTS]);

    render(<McpGuide />);

    // Independent boundary counts
    expect(screen.getByTestId('mcp-guide-count-tools').textContent).toContain('8');
    expect(screen.getByTestId('mcp-guide-count-prompts').textContent).toContain('2');
    expect(screen.getByTestId('mcp-guide-count-handoff').textContent).toContain('1');

    // Boundary 1: 8 read-only tools + mode=ro + PRAGMA query_only=ON
    const defaultSection = screen.getByTestId('mcp-guide-boundary-default');
    for (const toolName of EXPECTED_8_TOOLS) {
      expect(within(defaultSection).getByTestId(`mcp-guide-tool-${toolName}`)).toBeTruthy();
    }
    expect(defaultSection.textContent).toContain('mode=ro');
    expect(defaultSection.textContent).toContain('PRAGMA query_only=ON');
    expect(defaultSection.textContent).toContain('list_action_items');

    // Boundary 2: 2 explicit review prompts + never enters default tools/list
    const promptsSection = screen.getByTestId('mcp-guide-boundary-prompts');
    for (const promptName of EXPECTED_2_PROMPTS) {
      expect(within(promptsSection).getByTestId(`mcp-guide-prompt-${promptName}`)).toBeTruthy();
    }
    expect(promptsSection.textContent).toContain('review_mcp --enable-review');
    expect(promptsSection.textContent).toContain('绝不进入默认 tools/list');
    expect(promptsSection.textContent).toContain('120s');
    expect(promptsSection.textContent).toContain('4,000');

    // Boundary 3: manual clipboard copy + explicit independence rule
    const handoffSection = screen.getByTestId('mcp-guide-boundary-handoff');
    expect(handoffSection.textContent).toContain('纯剪贴板复制');
    expect(screen.getByTestId('mcp-guide-independence-rule').textContent).toContain(
      MCP_INDEPENDENCE_STATEMENT,
    );
  });

  it('displays complete external disclosure risks and never implies global read protection', () => {
    render(<McpGuide clientConfigured={true} mcpAvailable={true} reviewPromptsEnabled={true} />);

    const riskBox = screen.getByTestId('mcp-guide-risk-disclosure');
    const txt = riskBox.textContent ?? '';
    expect(txt).toContain('历史会议纪要');
    expect(txt).toContain('转写');
    expect(txt).toContain('知识库摘录');
    expect(txt).toContain('转发至云端');
    expect(txt).toContain('外部模型费用');
    expect(txt).toContain('无法撤回');
    expect(txt).toContain('不得推断全局读取已受保护');
    expect(txt).toContain('不代替真实 stdio 协议握手验证');
  });

  it('honestly reports clientConfigured=false, mcpAvailable=false, and reviewPromptsEnabled=false without blocking manual copy', () => {
    render(
      <McpGuide
        darkMode={true}
        clientConfigured={false}
        mcpAvailable={false}
        reviewPromptsEnabled={false}
        copyPermitted={true}
      />,
    );

    const root = screen.getByTestId('w32-mcp-guide');
    expect(root.getAttribute('data-dark-mode')).toBe('true');
    expect(root.className).toContain('bg-slate-950');

    expect(screen.getByTestId('mcp-guide-badge-availability').textContent).toContain('未就绪');
    expect(screen.getByTestId('mcp-guide-availability-detail').textContent).toContain(
      '不影响手动编辑、逐字预览与复制本次交接文本',
    );

    expect(screen.getByTestId('mcp-guide-badge-client').textContent).toContain('未配置');
    expect(screen.getByTestId('mcp-guide-client-detail').textContent).toContain(
      '无 MCP 客户端时仍可独立完成本次手动交接复制',
    );

    expect(screen.getByTestId('mcp-guide-review-status').textContent).toContain('评审提示未启用');
    expect(screen.getByTestId('mcp-guide-review-detail').textContent).toContain('-32601');
    expect(screen.getByTestId('mcp-guide-review-detail').textContent).toContain('不代替真实协议验证');

    // copyPermitted=true stays valid even when mcpAvailable=false and clientConfigured=false
    expect(screen.getByTestId('mcp-guide-copy-status').textContent).toContain('已获许可');
    expect(screen.getByTestId('mcp-guide-copy-detail').textContent).toContain('不会配置、启动或授权任何 MCP 客户端');
  });

  it('keeps copyPermitted=false strictly unapproved even when MCP is configured and available', () => {
    render(
      <McpGuide
        darkMode={false}
        clientConfigured={true}
        mcpAvailable={true}
        reviewPromptsEnabled={true}
        copyPermitted={false}
      />,
    );

    const root = screen.getByTestId('w32-mcp-guide');
    expect(root.getAttribute('data-dark-mode')).toBe('false');
    expect(root.className).toContain('bg-white');

    expect(screen.getByTestId('mcp-guide-badge-client').textContent).toContain('已配置');
    expect(screen.getByTestId('mcp-guide-client-detail').textContent).toContain(
      '已配置外部客户端不等于同意复制本次交接文字',
    );
    expect(screen.getByTestId('mcp-guide-review-status').textContent).toContain('仍须协议验证');
    expect(screen.getByTestId('mcp-guide-copy-status').textContent).toContain('未批准');
    expect(screen.getByTestId('mcp-guide-copy-detail').textContent).toContain(
      '即使外部 MCP 客户端已配置或正在运行，也不会自动复制或外发任何交接文本',
    );
  });

  it('covers all McpGuideProps combinations with zero copilotBridge, network, storage, clipboard, or launch switch side effects', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    const lsSetSpy = vi.spyOn(Storage.prototype, 'setItem');
    const clipboardSpy = vi.fn();
    const originalClipboardDesc = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: clipboardSpy },
    });

    try {
      const boolChoices: Array<boolean | undefined> = [undefined, false, true];
      const combos: McpGuideProps[] = [];
      for (const darkMode of [false, true]) {
        for (const clientConfigured of boolChoices) {
          for (const mcpAvailable of boolChoices) {
            for (const reviewPromptsEnabled of [false, true]) {
              for (const copyPermitted of [false, true]) {
                combos.push({
                  darkMode,
                  clientConfigured,
                  mcpAvailable,
                  reviewPromptsEnabled,
                  copyPermitted,
                });
              }
            }
          }
        }
      }

      for (const props of combos) {
        const { container, unmount } = render(<McpGuide {...props} />);
        // Zero interactive switches/buttons that could launch/restart MCP or write configs
        expect(container.querySelectorAll('button')).toHaveLength(0);
        expect(FORBIDDEN_HANDOFF_UI_RE.test(container.textContent ?? '')).toBe(false);
        unmount();
      }

      expect(bridgeAccessCount).toBe(0);
      expect(fetchSpy).not.toHaveBeenCalled();
      expect(lsSetSpy).not.toHaveBeenCalled();
      expect(clipboardSpy).not.toHaveBeenCalled();
    } finally {
      if (originalClipboardDesc) {
        Object.defineProperty(navigator, 'clipboard', originalClipboardDesc);
      } else {
        delete (navigator as unknown as Record<string, unknown>).clipboard;
      }
    }
  });

  it('enforces static source purity (zero Node/Electron imports, zero bridge, zero forbidden phrases)', () => {
    const source = fs.readFileSync(MCP_GUIDE_PATH, 'utf-8');
    expect(source).not.toMatch(/from\s+['"](?:electron|fs|node:fs|child_process|node:child_process)['"]/);
    expect(source).not.toContain('window.copilotBridge');
    expect(source).not.toContain('bridgeClient');
    expect(source).not.toContain('localStorage');
    expect(source).not.toContain('sessionStorage');
    expect(source).not.toContain('indexedDB');
    expect(source).not.toContain('navigator.clipboard');
    expect(FORBIDDEN_HANDOFF_UI_RE.test(source)).toBe(false);
  });
});
