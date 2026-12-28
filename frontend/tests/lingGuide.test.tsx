import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { guideOutput } from '../src/utils/guideOutput';
import { App } from '../src/App';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { useThemeStore } from '../src/stores/themeStore';
import { HelpCenterModal } from '../src/components/help/HelpCenterModal';
import { ProductTourModal } from '../src/components/help/ProductTourModal';

describe('小聆产品导览', () => {
  it('声音来源匹配选中或默认的设备，不以枚举首项替代断开的设备', () => {
    const first = { id: 'a', name: 'A', is_default: false, is_loopback: true, sample_rate: 48000, channels: 2 };
    const selected = { ...first, id: 'b', name: 'B', is_default: true };
    const devices = { outputs: [first, selected], inputs: [], backend: 'wasapi', is_mock: false };
    expect(guideOutput(devices, 'default')).toBe(selected);
    expect(guideOutput(devices, 'a')).toBe(first);
    expect(guideOutput(devices, 'disconnected')).toBeUndefined();
    expect(guideOutput({ ...devices, is_mock: true }, 'b')).toBeUndefined();
  });

  it('六步均展示对应任务的可读示例，避免重新挂载旧版导览截图', () => {
    const steps = [
      ['welcome', '欢迎使用 Meeting Copilot', /声音.*模型.*文档/],
      ['workbench', '左边听，中间看，右边问', /实时转写.*人话解释.*追问/],
      ['knowledge-base', '让解释有据可查', /导入文档.*已就绪/],
      ['start-privacy', '先确认，再开始记录', /参会人同意.*系统声.*麦克风/],
      ['explain-ask', '一键解释，点开核对', /和以往需求的关系.*原文/],
      ['history-security', '散会后继续跟进', /导出 Markdown.*行动项/],
    ] as const;
    render(<ProductTourModal open mode="manual" appVersion="unit" onComplete={vi.fn()} onSkip={vi.fn()} />);

    for (const [index, [id, title, example]] of steps.entries()) {
      if (index > 0) fireEvent.click(screen.getByRole('button', { name: '下一步' }));
      expect(screen.getByRole('heading', { name: title })).toBeVisible();
      const preview = screen.getByTestId(`product-tour-image-${id}`);
      expect(preview).toHaveTextContent('操作示例');
      expect(preview).toHaveTextContent(example);
      expect(screen.getByRole('dialog').querySelector('img[src*=".svg"]')).toBeNull();
    }
  });
});

describe('帮助中心的操作与说明', () => {
  it.each([
    ['快捷键', '修改全局快捷键', 'appearance'],
    ['隐私与安全', '查看各项发送范围', 'scope'],
  ] as const)('从%s关闭帮助中心并打开目标设置', (tab, action, section) => {
    const onOpenSettings = vi.fn();
    const onOpenChange = vi.fn();
    render(
      <HelpCenterModal
        open appVersion="unit" onOpenChange={onOpenChange}
        onReplayTour={vi.fn()} onOpenSettings={onOpenSettings}
      />,
    );
    fireEvent.click(screen.getByRole('tab', { name: tab }));
    fireEvent.click(screen.getByRole('button', { name: action }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(onOpenSettings).toHaveBeenCalledExactlyOnceWith(section);
  });

  it('列出正确的全局默认按键，未接入设置时不显示无效跳转', () => {
    render(<HelpCenterModal open appVersion="unit" onOpenChange={vi.fn()} onReplayTour={vi.fn()} />);
    fireEvent.click(screen.getByRole('tab', { name: '快捷键' }));
    for (const key of ['M', 'R', 'E', 'Q', 'B', 'H']) {
      expect(screen.getByText(`Alt + Shift + ${key}`)).toBeVisible();
    }
    expect(screen.queryByRole('button', { name: '修改全局快捷键' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: '隐私与安全' }));
    expect(screen.queryByRole('button', { name: '查看各项发送范围' })).not.toBeInTheDocument();
  });

  it('常见问题区分首次安装欢迎页与版本更新导览', () => {
    render(<HelpCenterModal open appVersion="unit" onOpenChange={vi.fn()} onReplayTour={vi.fn()} />);
    fireEvent.click(screen.getByRole('tab', { name: '常见问题' }));
    expect(screen.getByText(/首次安装.*欢迎页.*更新版本.*导览/)).toBeVisible();
  });
});

describe('从引导与帮助进入设置', () => {
  beforeEach(() => {
    vi.spyOn(useConnectionStore.getState(), 'initialize').mockResolvedValue(undefined);
    useSettingsStore.setState({ hasLoadedSettings: true, loading: false, audioDevices: null });
    render(<App />);
  });

  afterEach(() => {
    cleanup();
    useThemeStore.getState().reset();
    useSettingsStore.getState().reset();
  });

  function openHelpAction(tab: string, action: string) {
    fireEvent.keyDown(window, { key: 'F1' });
    fireEvent.click(screen.getByTestId('help-browse'));
    const help = within(screen.getByTestId('help-center-modal'));
    fireEvent.click(help.getByRole('tab', { name: tab }));
    fireEvent.click(help.getByRole('button', { name: action }));
  }

  it('导览翻页时快捷命令和帮助中心不会叠加在示例上', () => {
    fireEvent.click(screen.getByTestId('onboarding-configure-btn'));
    openHelpAction('产品导览', '重看导览');
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    fireEvent.keyDown(window, { key: 'F1' });
    expect(screen.queryByTestId('command-palette-dialog')).not.toBeInTheDocument();
    expect(screen.queryByTestId('help-center-modal')).not.toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(screen.getByTestId('product-tour-title')).toHaveTextContent('左边听，中间看，右边问');
  });

  it('首次欢迎页与会前清单的声音检查都定位至音频设置', () => {
    const welcome = within(screen.getByTestId('first-launch-welcome'));
    fireEvent.click(welcome.getByRole('button', { name: /检查系统回采/ }));
    expect(screen.getByTestId('settings-panel-audio')).toBeVisible();
    expect(screen.queryByTestId('product-tour-modal')).not.toBeInTheDocument();
    fireEvent.keyDown(window, { key: '1', ctrlKey: true });
    const checklist = within(screen.getByLabelText('开会前准备清单'));
    fireEvent.click(checklist.getByRole('button', { name: /系统回采/ }));
    expect(screen.getByTestId('settings-panel-audio')).toBeVisible();
  });

  it.each([
    ['快捷键', '修改全局快捷键', 'global-shortcuts-card'],
    ['隐私与安全', '查看各项发送范围', 'settings-data-send-scope'],
  ])('重复跳到%s仍定位焦点，并保留未提交的服务商草稿', (tab, action, anchor) => {
    fireEvent.click(screen.getByTestId('onboarding-configure-btn'));
    const settings = screen.getByTestId('settings-page');
    fireEvent.change(screen.getByLabelText('实时解释与纪要模型'), { target: { value: 'qwen-max' } });
    for (let visit = 0; visit < 2; visit++) {
      openHelpAction(tab, action);
      expect(screen.getByTestId(anchor)).toHaveFocus();
      expect(screen.getByTestId('settings-page')).toBe(settings);
      fireEvent.click(screen.getByTestId('settings-nav-providers'));
      expect(screen.getByLabelText('实时解释与纪要模型')).toHaveValue('qwen-max');
    }
  });

  it('首次引导内从帮助直接进入设置不叠加导览，重看欢迎页返回后保留草稿', () => {
    openHelpAction('隐私与安全', '查看各项发送范围');
    expect(screen.queryByTestId('product-tour-modal')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('settings-nav-providers'));
    fireEvent.change(screen.getByLabelText('实时解释与纪要模型'), { target: { value: 'qwen-max' } });
    openHelpAction('产品导览', '查看欢迎页');
    fireEvent.click(screen.getByTestId('onboarding-later-btn'));
    expect(screen.queryByTestId('first-launch-welcome')).not.toBeInTheDocument();
    expect(screen.getByLabelText('实时解释与纪要模型')).toBeVisible();
    expect(screen.getByLabelText('实时解释与纪要模型')).toHaveValue('qwen-max');

    fireEvent.click(screen.getByTestId('settings-nav-audio'));
    openHelpAction('产品导览', '查看欢迎页');
    fireEvent.click(screen.getByTestId('first-launch-step1-btn'));
    expect(screen.getByLabelText('实时解释与纪要模型')).toHaveValue('qwen-max');
  });
});
