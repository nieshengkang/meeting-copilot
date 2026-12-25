// @vitest-environment jsdom
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../src/App';
import { PrivacyConsentModal } from '../src/components/meeting/PrivacyConsentModal';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { useThemeStore } from '../src/stores/themeStore';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

describe('P2 ProductTourModal vs PrivacyConsentModal layering & yield', () => {
  beforeEach(() => {
    window.localStorage.clear();
    useMeetingStore.getState().reset();
    useThemeStore.setState({
      onboardingDismissed: true,
      tourSeenVersion: '1.0.0',
    });
    useSettingsStore.setState({
      settings: {
        ...structuredClone(DEFAULT_APP_SETTINGS),
        asr: {
          ...DEFAULT_APP_SETTINGS.asr,
          provider: 'volcengine',
        },
      },
      hasLoadedSettings: true,
      loading: false,
      error: null,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    useMeetingStore.getState().reset();
  });

  it('portals PrivacyConsentModal directly into document.body with z-[65] above z-[60] dialogs', () => {
    const { container } = render(
      <PrivacyConsentModal open onConfirm={vi.fn()} onCancel={vi.fn()} />,
    );
    const modal = screen.getByTestId('privacy-consent-modal');
    expect(modal.parentElement).toBe(document.body);
    expect(container.contains(modal)).toBe(false);
    expect(modal.className).toContain('z-[65]');
  });

  it('yields auto ProductTourModal while PrivacyConsentModal is open or meeting is active, and restores on cancel', async () => {
    vi.spyOn(useConnectionStore.getState(), 'initialize').mockResolvedValue(undefined);
    render(<App />);

    // Dismiss the startup welcome page first (it shows on every cold boot while idle)
    const backBtn = await screen.findByTestId('onboarding-later-btn');
    fireEvent.click(backBtn);

    // Version upgrade triggers auto product tour (tourSeenVersion='1.0.0' vs current appVersion)
    await waitFor(() => {
      expect(screen.getByTestId('product-tour-modal')).toBeInTheDocument();
    });

    // Opening privacy consent modal must dismiss/yield tour immediately without swallowing tourSeenVersion
    act(() => {
      useMeetingStore.setState({ privacyModalOpen: true });
    });
    await waitFor(() => {
      expect(screen.queryByTestId('product-tour-modal')).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('privacy-consent-modal')).toBeInTheDocument();
    expect(screen.getByTestId('confirm-privacy-consent')).toBeEnabled();
    expect(useThemeStore.getState().tourSeenVersion).toBe('1.0.0');

    // Canceling privacy consent while idle restores the version-upgrade tour
    act(() => {
      useMeetingStore.setState({ privacyModalOpen: false, meetingState: 'idle' });
    });
    await waitFor(() => {
      expect(screen.getByTestId('product-tour-modal')).toBeInTheDocument();
    });

    // Starting a meeting hides the auto product tour so it never interrupts live listening
    act(() => {
      useMeetingStore.setState({ meetingState: 'listening' });
    });
    await waitFor(() => {
      expect(screen.queryByTestId('product-tour-modal')).not.toBeInTheDocument();
    });
  });
});
