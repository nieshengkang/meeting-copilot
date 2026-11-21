import { useEffect, useState } from 'react';
import { FloatingOverlayView } from './components/meeting/FloatingOverlayView';
import { Sidebar, type NavTab } from './components/Sidebar';
import { TopStatusBar } from './components/TopStatusBar';
import { HistoryPage, type HistoryDetailTab } from './pages/HistoryPage';
import { KnowledgeBasePage } from './pages/KnowledgeBasePage';
import { MeetingPage } from './pages/MeetingPage';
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
  return new URLSearchParams(raw).get('window') === 'floating';
}

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>('settings');
  const [historyTarget, setHistoryTarget] = useState<{
    meetingId: string;
    tab: HistoryDetailTab;
  } | null>(null);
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
          {activeTab === 'meeting' ? (
            <MeetingPage
              onNavigateToHistory={(meetingId, tab = 'summary') => {
                setHistoryTarget({ meetingId, tab });
                setActiveTab('history');
              }}
            />
          ) : null}

          {activeTab === 'knowledge' ? <KnowledgeBasePage /> : null}

          {activeTab === 'history' ? (
            <HistoryPage
              initialMeetingId={historyTarget?.meetingId ?? null}
              initialTab={historyTarget?.tab ?? 'transcript'}
            />
          ) : null}

          {activeTab === 'settings' ? <SettingsPage /> : null}
        </main>
      </div>
    </div>
  );
}

export default App;
