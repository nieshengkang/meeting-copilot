import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GlobalShortcutsCard } from '../src/components/settings/GlobalShortcutsCard';
import type { GlobalShortcutStatus } from '../src/types/bridge';

const custom: GlobalShortcutStatus = {
  id: 'toggle_floating',
  label: '显示 / 隐藏悬浮窗',
  accelerator: 'Alt+Shift+L',
  registered: true,
  conflict: false,
};

function expectReadOnlyDefaults() {
  const keys = screen.getAllByTestId(/^record-shortcut-/);
  expect(keys.map((key) => key.textContent)).toEqual(
    ['M', 'R', 'E', 'Q', 'B', 'H'].map((letter) => `Alt + Shift + ${letter}`),
  );
  for (const key of keys) expect(key).toBeDisabled();
  expect(screen.getByTestId('reset-global-shortcuts-btn')).toBeDisabled();
  expect(screen.queryByText('已生效')).not.toBeInTheDocument();
  expect(screen.queryByText('热键冲突')).not.toBeInTheDocument();
}

describe('全局快捷键的桌面注册状态', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('无桌面桥接时仅展示默认组合，保留帮助中心跳转锚点', () => {
    vi.stubGlobal('copilotBridge', undefined);
    render(<GlobalShortcutsCard embedded />);
    const card = screen.getByTestId('global-shortcuts-card');
    expect(card).toHaveAttribute('id', 'settings-shortcuts');
    expect(card).toHaveAttribute('tabindex', '-1');
    expect(card).toHaveTextContent('请在桌面客户端中修改');
    expectReadOnlyDefaults();
  });

  it.each([
    ['读取被拒绝', () => Promise.reject(new Error('IPC unavailable'))],
    ['返回空列表', () => Promise.resolve([])],
    ['读取同步出错', () => { throw new Error('IPC unavailable'); }],
  ] as const)('%s时，即使提供写入接口也不能录制或重置', async (_, getGlobalShortcuts) => {
    const setGlobalShortcuts = vi.fn();
    const resetGlobalShortcuts = vi.fn();
    vi.stubGlobal('copilotBridge', { getGlobalShortcuts, setGlobalShortcuts, resetGlobalShortcuts });
    render(<GlobalShortcutsCard />);
    expect(screen.getByText(/正在读取全局快捷键/)).toBeVisible();
    expectReadOnlyDefaults();
    expect(await screen.findByText(/无法读取全局快捷键/)).toBeVisible();
    expectReadOnlyDefaults();
    fireEvent.click(screen.getByTestId('record-shortcut-toggle_floating'));
    fireEvent.keyDown(window, { key: 'L', altKey: true, shiftKey: true });
    fireEvent.click(screen.getByTestId('reset-global-shortcuts-btn'));
    expect(setGlobalShortcuts).not.toHaveBeenCalled();
    expect(resetGlobalShortcuts).not.toHaveBeenCalled();
  });

  it('仅读取接口可用时展示实际组合，仅在注册成功时显示已生效', async () => {
    vi.stubGlobal('copilotBridge', {
      getGlobalShortcuts: async () => [
        custom,
        { ...custom, id: 'boss_hide', label: '隐藏窗口', accelerator: 'Alt+Shift+H', registered: false },
      ],
    });
    render(<GlobalShortcutsCard />);
    expect(await screen.findByRole('button', { name: '修改快捷键，显示 / 隐藏悬浮窗，Alt+Shift+L' })).toBeDisabled();
    expect(screen.getByTestId('global-shortcut-row-toggle_floating')).toHaveTextContent('已生效');
    expect(screen.getByTestId('global-shortcut-row-boss_hide')).toHaveTextContent('未生效');
    expect(screen.getByTestId('reset-global-shortcuts-btn')).toBeDisabled();
  });

  it('录制时按 Esc 取消并保留当前组合，缺少重置接口时不能恢复默认', async () => {
    const setGlobalShortcuts = vi.fn();
    vi.stubGlobal('copilotBridge', { getGlobalShortcuts: async () => [custom], setGlobalShortcuts });
    render(<GlobalShortcutsCard />);
    const key = await screen.findByText('Alt + Shift + L');
    fireEvent.click(key);
    expect(key).toHaveTextContent('请按下组合键');
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(key).toHaveTextContent('Alt + Shift + L');
    expect(setGlobalShortcuts).not.toHaveBeenCalled();
    expect(screen.getByTestId('reset-global-shortcuts-btn')).toBeDisabled();
  });
});
