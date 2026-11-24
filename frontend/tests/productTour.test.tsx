// @vitest-environment jsdom
import fs from 'node:fs';
import path from 'node:path';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { HelpCenterModal } from '../src/components/help/HelpCenterModal';
import {
  PRODUCT_TOUR_MANIFEST,
  ProductTourModal,
} from '../src/components/help/ProductTourModal';
import {
  UI_PREF_KEYS,
  shouldAutoShowProductTour,
  useThemeStore,
} from '../src/stores/themeStore';

describe('M7-FE-003: Versioned Product Tour & Help Center', () => {
  beforeEach(() => {
    window.localStorage.clear();
    useThemeStore.getState().reset();
  });

  it('auto-shows on first install and version change, suppresses on same version', () => {
    // First install (null) -> auto show
    expect(shouldAutoShowProductTour('1.1.6', null)).toBe(true);

    // Same version seen -> do not auto show
    useThemeStore.getState().setTourSeenVersion('1.1.6');
    expect(window.localStorage.getItem(UI_PREF_KEYS.tourSeenVersion)).toBe('1.1.6');
    expect(shouldAutoShowProductTour('1.1.6', useThemeStore.getState().tourSeenVersion)).toBe(
      false,
    );

    // Version updated -> auto show again
    expect(shouldAutoShowProductTour('1.2.0', useThemeStore.getState().tourSeenVersion)).toBe(
      true,
    );

    // Independent of onboardingDismissed
    expect(useThemeStore.getState().onboardingDismissed).toBe(false);
    useThemeStore.getState().setOnboardingDismissed(true);
    expect(useThemeStore.getState().tourSeenVersion).toBe('1.1.6');
  });

  it('navigates all 6 tour pages via buttons and keyboard arrows, and fires skip/complete', () => {
    const onComplete = vi.fn();
    const onSkip = vi.fn();

    render(
      <ProductTourModal
        open
        appVersion="1.1.6"
        mode="auto"
        onComplete={onComplete}
        onSkip={onSkip}
      />,
    );

    expect(screen.getByTestId('product-tour-title').textContent).toBe(
      PRODUCT_TOUR_MANIFEST.pages[0].title,
    );

    // Next button advances to page 2
    fireEvent.click(screen.getByTestId('product-tour-next-btn'));
    expect(screen.getByTestId('product-tour-title').textContent).toBe(
      PRODUCT_TOUR_MANIFEST.pages[1].title,
    );

    // ArrowRight advances to page 3, ArrowLeft returns to page 2
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(screen.getByTestId('product-tour-title').textContent).toBe(
      PRODUCT_TOUR_MANIFEST.pages[2].title,
    );
    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(screen.getByTestId('product-tour-title').textContent).toBe(
      PRODUCT_TOUR_MANIFEST.pages[1].title,
    );

    // Jump to last page via dot and click finish
    fireEvent.click(screen.getByTestId('product-tour-dot-5'));
    expect(screen.getByTestId('product-tour-title').textContent).toBe(
      PRODUCT_TOUR_MANIFEST.pages[5].title,
    );
    fireEvent.click(screen.getByTestId('product-tour-finish-btn'));
    expect(onComplete).toHaveBeenCalledTimes(1);

    // Skip button
    fireEvent.click(screen.getByTestId('product-tour-skip-btn'));
    expect(onSkip).toHaveBeenCalledTimes(1);
  });

  it('opens Help Center tabs and replays tour without changing tourSeenVersion', () => {
    useThemeStore.getState().setTourSeenVersion('1.1.5');
    const onReplayTour = vi.fn();
    const onOpenChange = vi.fn();

    render(
      <HelpCenterModal
        open
        appVersion="1.1.6"
        onOpenChange={onOpenChange}
        onReplayTour={onReplayTour}
      />,
    );

    fireEvent.click(screen.getByTestId('help-tab-shortcuts'));
    expect(screen.getByText('Ctrl + K')).toBeTruthy();

    fireEvent.click(screen.getByTestId('help-tab-privacy'));
    expect(screen.getByText(/127\.0\.0\.1/)).toBeTruthy();

    fireEvent.click(screen.getByTestId('help-tab-faq'));
    expect(screen.getByText(/不勾选任何知识库可以开始会议吗/)).toBeTruthy();

    fireEvent.click(screen.getByTestId('help-tab-tour'));
    fireEvent.click(screen.getByTestId('help-replay-tour-btn'));
    expect(onReplayTour).toHaveBeenCalledTimes(1);
    expect(useThemeStore.getState().tourSeenVersion).toBe('1.1.5');
  });

  it('validates tour-manifest.json: 6 existing assets, non-empty alt, under 8MB budget, no secrets', () => {
    const assetsDir = path.resolve(__dirname, '../src/assets/onboarding');
    expect(PRODUCT_TOUR_MANIFEST.pages).toHaveLength(6);

    let totalBytes = 0;
    for (const page of PRODUCT_TOUR_MANIFEST.pages) {
      expect(page.alt.trim().length).toBeGreaterThan(5);
      expect(page.callouts.length).toBeGreaterThan(0);

      const filePath = path.join(assetsDir, page.imageFile);
      expect(fs.existsSync(filePath)).toBe(true);
      const stat = fs.statSync(filePath);
      expect(stat.size).toBeGreaterThan(0);
      totalBytes += stat.size;

      const content = fs.readFileSync(filePath, 'utf-8');
      expect(content).not.toMatch(/sk-[a-zA-Z0-9]{20,}/);
      expect(content).not.toMatch(/[A-Z]:\\\\Users\\\\/);
    }

    expect(totalBytes).toBeLessThanOrEqual(8 * 1024 * 1024);
  });
});
