import { useEffect, useState } from 'react';
import { FloatingOverlayView } from './components/meeting/FloatingOverlayView';
import { Sidebar, type NavTab } from './components/Sidebar';
import { TopStatusBar } from './components/TopStatusBar';
import { KnowledgeBasePage } from './pages/KnowledgeBasePage';
import { MeetingPage } from './pages/MeetingPage';
import { PlaceholderPage } from './pages/PlaceholderPage';
import { SettingsPage } from './pages/SettingsPage';
import { getCopilotBridge } from './services/bridgeClient';
import { useConnectionStore } from './stores/connectionStore';
import { useSettingsStore } from './stores/settingsStore';

export function isFloatingWindowRoute(search?: string): boolean {
  const raw =
    search !== undefined
      ? search
      : typeof window !== 'undefined'
        ? window.location.search
        : '';
  return raw.includes('window=floating');
}

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>('settings');
  const initialize = useConnectionStore((s) => s.initialize);
  const teardown = useConnectionStore((s) => s.teardown);
  const apiClient = useConnectionStore((s) => s.apiClient);
  const loadSettings = useSettingsStore((s) => s.loadSettings);
  const isFloating = isFloatingWindowRoute();

  useEffect(() => {
    void initialize();
    return () => {
      teardown();
    };
  }, [initialize, teardown]);

  useEffect(() => {
    if (apiClient) {
      void loadSettings(apiClient, getCopilotBridge()).catch(() => undefined);
    }
  }, [apiClient, loadSettings]);

  if (isFloating) {
    return <FloatingOverlayView />;
  }

  return (
    <div className="flex h-full w-full overflow-hidden bg-slate-50 text-slate-900">
      <Sidebar activeTab={activeTab} onSelectTab={setActiveTab} />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopStatusBar />

        <main className="flex-1 overflow-y-auto">
          {activeTab === 'meeting' ? <MeetingPage /> : null}

          {activeTab === 'knowledge' ? <KnowledgeBasePage /> : null}

          {activeTab === 'history' ? (
            <PlaceholderPage
              title="历史会议与会后纪要"
              milestone="M5（V1.0 增强）"
              description="回看历史需求评审转写与解释记录，一键生成结构化 Markdown 会议纪要并导出。"
              plannedItems={[
                '历史会议列表、时间轴回看与全文检索',
                '会后一键生成纪要并导出 .md 文件',
                '业务术语表管理与 ASR 热词同步',
              ]}
            />
          ) : null}

          {activeTab === 'settings' ? <SettingsPage /> : null}
        </main>
      </div>
    </div>
  );
}

export default App;
