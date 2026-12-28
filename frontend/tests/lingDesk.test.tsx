import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RecentMeetings } from '../src/components/meeting/MeetingLobby';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { useThemeStore } from '../src/stores/themeStore';
import { DEFAULT_APP_SETTINGS, type MeetingListResponse } from '../src/types/contract';

const recent: MeetingListResponse = {
  items: [{
    id: 'review-42', title: '需求评审', status: 'ended', source_mode: 'live',
    started_at: '2026-12-27T01:00:00Z', ended_at: '2026-12-27T01:15:00Z',
    duration_s: 900, speaker_count: 2, utterance_count: 12, segment_count: 3, has_summary: true,
  }],
  total: 1,
};

function connect(listMeetings: LocalCoreApiClient['listMeetings']) {
  useConnectionStore.setState({ apiClient: { listMeetings } as LocalCoreApiClient });
}

afterEach(() => {
  cleanup();
  useConnectionStore.setState({ apiClient: null });
  useSettingsStore.getState().reset();
  useThemeStore.getState().reset();
  useKbStore.getState().reset();
});

describe('会前工作台', () => {
  it('在模型、文档与真实回采均就绪时自动隐藏清单，模拟输出不计入就绪', () => {
    const devices = {
      outputs: [{
        id: 'out', name: '扬声器', is_default: true, is_loopback: true,
        sample_rate: 48000, channels: 2,
      }],
      inputs: [], backend: 'wasapi', is_mock: false,
    };
    useSettingsStore.setState({
      hasLoadedSettings: true,
      settings: {
        ...structuredClone(DEFAULT_APP_SETTINGS),
        asr: { ...DEFAULT_APP_SETTINGS.asr, provider: 'volcengine' },
      },
      audioDevices: { ...devices, is_mock: true, backend: 'mock' },
    });
    useKbStore.setState({ kbs: [{
      id: 'kb', name: '项目资料', description: '', enabled: true, doc_count: 1, chunk_count: 1,
      embedding_provider: 'dashscope', embedding_model: 'text-embedding-v3', embedding_dim: 1024,
      needs_reindex: false, created_at: '2026-12-26T00:00:00Z', updated_at: '2026-12-26T00:00:00Z',
    }] });
    render(<MeetingPage isActive />);
    expect(screen.getByLabelText('开会前准备清单')).toHaveTextContent('已完成 2 / 3');
    act(() => useSettingsStore.setState({ audioDevices: devices }));
    expect(screen.queryByLabelText('开会前准备清单')).not.toBeInTheDocument();
    expect(useThemeStore.getState().readinessChecklistDismissed).toBe(false);
  });

  it('等设置加载后再提示配置，手动收起的清单在重进页面时保持收起', () => {
    useSettingsStore.setState({ hasLoadedSettings: false });
    const { unmount } = render(<MeetingPage isActive />);
    expect(screen.queryByLabelText('开会前准备清单')).not.toBeInTheDocument();
    act(() => useSettingsStore.setState({ hasLoadedSettings: true }));
    const panel = within(screen.getByLabelText('开会前准备清单'));
    expect(panel.getByText('去配置')).toBeVisible();
    fireEvent.click(panel.getByRole('button', { name: '收起准备清单' }));
    expect(screen.queryByLabelText('开会前准备清单')).not.toBeInTheDocument();
    unmount();
    render(<MeetingPage isActive />);
    expect(screen.queryByLabelText('开会前准备清单')).not.toBeInTheDocument();
  });

  it('最近会议按 ID 打开，查看全部走独立的历史入口', async () => {
    const list = vi.fn().mockResolvedValue(recent);
    connect(list);
    const open = vi.fn();
    const browse = vi.fn();
    render(<MeetingPage isActive onNavigateToHistory={open} onBrowseHistory={browse} />);
    const panel = within(screen.getByLabelText('最近会议'));
    fireEvent.click(await panel.findByRole('button', { name: /需求评审.*已有纪要/ }));
    expect(list).toHaveBeenCalledWith({ limit: 4, offset: 0 }, expect.any(AbortSignal));
    expect(open).toHaveBeenCalledWith('review-42');
    expect(browse).not.toHaveBeenCalled();
    fireEvent.click(panel.getByRole('button', { name: '查看全部' }));
    expect(browse).toHaveBeenCalledTimes(1);
    expect(open).toHaveBeenCalledTimes(1);
  });

  it('读取失败与无记录分开呈现，重新加载后清除错误提示', async () => {
    const list = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ items: [], total: 0 });
    connect(list);
    render(<RecentMeetings onOpen={vi.fn()} />);
    expect(await screen.findByText('暂时无法读取最近会议')).toBeVisible();
    expect(screen.queryByText('还没有会议记录')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重新加载' }));
    expect(await screen.findByText('还没有会议记录')).toBeVisible();
    expect(list).toHaveBeenCalledTimes(2);
    expect(screen.queryByText('暂时无法读取最近会议')).not.toBeInTheDocument();
  });

  it('切换连接取消在途请求，旧结果迟到也不会覆盖当前列表', async () => {
    let resolveOld!: (response: MeetingListResponse) => void;
    const pending = new Promise<MeetingListResponse>((resolve) => { resolveOld = resolve; });
    const oldList = vi.fn<LocalCoreApiClient['listMeetings']>(() => pending);
    connect(oldList);
    render(<RecentMeetings onOpen={vi.fn()} />);
    expect(screen.getByRole('status')).toHaveTextContent('正在读取本地会议');
    const signal = oldList.mock.calls[0][1];
    expect(signal?.aborted).toBe(false);
    act(() => connect(vi.fn().mockResolvedValue(recent)));
    expect(signal?.aborted).toBe(true);
    expect(await screen.findByText('需求评审')).toBeVisible();
    await act(async () => { resolveOld({ items: [], total: 0 }); await pending; });
    expect(screen.getByText('需求评审')).toBeVisible();
    expect(screen.queryByText('还没有会议记录')).not.toBeInTheDocument();
  });
});
