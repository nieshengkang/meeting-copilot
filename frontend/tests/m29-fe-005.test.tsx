// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  addAgendaQuestion,
  clearAgendaDraft,
  createAgendaDraftState,
  formatAgendaText,
  removeAgendaQuestion,
} from '../src/agent/AgendaDraft';
import { CounterExample } from '../src/agent/CounterExample';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('M29-FE-005 interactive counterfactual simulator & agenda draft', () => {
  it('W29-08-01: syncs threshold, remaining time, and actions across 0/15/18/30/35 minutes', () => {
    render(
      <CounterExample
        snapshotKey="snap-v4"
        initialDraft="v4"
        initialOrderType="normal"
        initialPaymentState="unpaid_confirmed"
        initialMinutes={0}
      />,
    );

    const expectSnapshot = (
      mins: number,
      meetingAction: string,
      draftAction: string,
      remainingText: string,
      comparisonText: string,
    ) => {
      fireEvent.click(screen.getByTestId(`ce-preset-${mins}`));
      expect(screen.getByTestId('ce-elapsed-display').textContent).toBe(`${mins} 分钟`);
      expect(screen.getByTestId('ce-strict-meeting-action').textContent).toBe(meetingAction);
      expect(screen.getByTestId('ce-strict-draft-action').textContent).toBe(draftAction);
      expect(screen.getByTestId('ce-meeting-threshold').textContent).toBe('30 分钟（1800s）');
      expect(screen.getByTestId('ce-draft-threshold').textContent).toBe('30 分钟（1800s）');
      expect(screen.getByTestId('ce-meeting-remaining').textContent).toBe(remainingText);
      expect(screen.getByTestId('ce-draft-remaining').textContent).toBe(remainingText);
      expect(screen.getByTestId('ce-strict-comparison').textContent).toContain(comparisonText);
    };

    expectSnapshot(0, '继续等待', '继续等待', '30 分钟（1800s）', '一致');
    expectSnapshot(15, '继续等待', '继续等待', '15 分钟（900s）', '一致');
    expectSnapshot(18, '继续等待', '继续等待', '12 分钟（720s）', '一致');
    expectSnapshot(30, '关闭订单', '关闭订单', '0 分钟（0s）', '一致');
    expectSnapshot(35, '关闭订单', '关闭订单', '0 分钟（0s）', '一致');

    // Switch to seckill order (15m threshold) and verify 15/18m flip immediately.
    fireEvent.click(screen.getByTestId('ce-order-seckill'));
    fireEvent.click(screen.getByTestId('ce-preset-15'));
    expect(screen.getByTestId('ce-meeting-threshold').textContent).toBe('15 分钟（900s）');
    expect(screen.getByTestId('ce-strict-meeting-action').textContent).toBe('关闭订单');
    expect(screen.getByTestId('ce-meeting-remaining').textContent).toBe('0 分钟（0s）');
  });

  it('W29-08-02: switches order/payment states, renders dark mode with dual text+color indicators and focus order', () => {
    render(
      <CounterExample
        snapshotKey="snap-dark"
        initialDraft="v3"
        initialOrderType="normal"
        initialPaymentState="unpaid_confirmed"
        initialMinutes={18}
        darkMode
      />,
    );

    const panel = screen.getByTestId('counter-example-panel');
    expect(panel.getAttribute('data-dark-mode')).toBe('true');
    expect(screen.getByTestId('ce-assumed-tag').textContent).toBe('假设试算 · 不作为直接证据');

    // Enable hypothesis -> dual symbol+text conflict indicator
    const assumeToggle = screen.getByTestId('ce-assume-toggle') as HTMLInputElement;
    expect(assumeToggle.disabled).toBe(false);
    fireEvent.click(assumeToggle);
    const assumedBadge = screen.getByTestId('ce-assumed-comparison');
    expect(assumedBadge.textContent).toContain('✕');
    expect(assumedBadge.textContent).toContain('冲突');
    // Strict column stays strictly separated (缺条件, NOT overwritten by hypothesis conflict)
    expect(screen.getByTestId('ce-strict-comparison').textContent).toContain('!');
    expect(screen.getByTestId('ce-strict-comparison').textContent).toContain('缺条件');

    // Switch to stock -> hypothesis toggle disabled & stockTransition badge shown
    fireEvent.click(screen.getByTestId('ce-order-stock'));
    expect((screen.getByTestId('ce-assume-toggle') as HTMLInputElement).disabled).toBe(true);
    expect(screen.getByTestId('ce-stock-transition').textContent).toContain('待确认');

    // Switch to paid -> retains order
    fireEvent.click(screen.getByTestId('ce-payment-paid'));
    expect(screen.getByTestId('ce-strict-meeting-action').textContent).toBe('保留订单');
    expect(screen.getByTestId('ce-strict-draft-action').textContent).toBe('保留订单');

    // Verify logical keyboard-focusable controls exist in DOM order
    const focusables = [
      screen.getByTestId('ce-draft-v3'),
      screen.getByTestId('ce-order-stock'),
      screen.getByTestId('ce-payment-paid'),
      screen.getByTestId('ce-minutes-slider'),
      screen.getByTestId('ce-add-agenda'),
    ];
    for (let i = 0; i < focusables.length - 1; i++) {
      expect(
        focusables[i].compareDocumentPosition(focusables[i + 1]) & Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
    }
  });

  it('W29-08-03: transitions conflict -> payment_unknown (zero ghost) -> restore, supports slider keyboard change, and resets on snapshotKey change', () => {
    const { rerender } = render(
      <CounterExample
        snapshotKey="snap-1"
        initialDraft="v3"
        initialOrderType="normal"
        initialPaymentState="unpaid_confirmed"
        initialMinutes={18}
      />,
    );

    const toggle = screen.getByTestId('ce-assume-toggle') as HTMLInputElement;
    fireEvent.click(toggle);
    expect(screen.getByTestId('ce-assumed-comparison').textContent).toContain('冲突');
    expect(screen.getByTestId('ce-assumed-draft-action').textContent).toBe('关闭订单');

    // Switch to payment_unknown -> NO old conflict ghost, NEVER 关闭订单
    fireEvent.click(screen.getByTestId('ce-payment-payment_unknown'));
    expect(screen.getByTestId('ce-assumed-comparison').textContent).not.toContain('冲突');
    expect(screen.getByTestId('ce-assumed-draft-action').textContent).toBe('无法判定');
    expect(screen.getByTestId('ce-missing-list').textContent).toContain('missing_retry_rule');

    // Restore back to unpaid_confirmed -> reversible
    fireEvent.click(screen.getByTestId('ce-payment-unpaid_confirmed'));
    expect(screen.getByTestId('ce-assumed-comparison').textContent).toContain('冲突');

    // Add item to agenda, then change slider via change event (keyboard value step)
    fireEvent.click(screen.getByTestId('ce-add-agenda'));
    expect(screen.getByTestId('ce-agenda-count').textContent).toBe('1');
    fireEvent.change(screen.getByTestId('ce-minutes-slider'), { target: { value: '30' } });
    expect(screen.getByTestId('ce-elapsed-display').textContent).toBe('30 分钟');
    expect(screen.getByTestId('ce-assumed-comparison').textContent).toContain('一致');

    // Rerendering with the same snapshotKey and a new inline callback MUST preserve toggle & agenda draft
    rerender(
      <CounterExample
        snapshotKey="snap-1"
        initialDraft="v3"
        initialOrderType="normal"
        initialPaymentState="unpaid_confirmed"
        initialMinutes={18}
        onDraftChange={() => {}}
      />,
    );
    expect((screen.getByTestId('ce-assume-toggle') as HTMLInputElement).checked).toBe(true);
    expect(screen.getByTestId('ce-agenda-count').textContent).toBe('1');

    // snapshotKey change atomically clears hypothesis toggle and agenda draft
    rerender(
      <CounterExample
        snapshotKey="snap-2"
        initialDraft="v3"
        initialOrderType="normal"
        initialPaymentState="unpaid_confirmed"
        initialMinutes={18}
        onDraftChange={() => {}}
      />,
    );
    expect((screen.getByTestId('ce-assume-toggle') as HTMLInputElement).checked).toBe(false);
    expect(screen.getByTestId('ce-assumed-inactive')).toBeTruthy();
    expect(screen.getByTestId('ce-agenda-count').textContent).toBe('0');
  });

  it('W29-08-04: deduplicates agenda items by key and question text with zero fetch and zero storage writes', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(() => {
      throw new Error('fetch must not be called');
    });
    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem');

    // Pure helper dedup check (different key, same normalized question text)
    let state = createAgendaDraftState('s1');
    const r1 = addAgendaQuestion(state, {
      key: 'k1',
      question: '  请确认  是否保留 30 分钟？ ',
      draft: 'v3',
      orderType: 'normal',
      paymentState: 'unpaid_confirmed',
      elapsedMinutes: 18,
      reason: 'r1',
      category: 'scope',
    });
    expect(r1.added).toBe(true);
    state = r1.state;

    const r2 = addAgendaQuestion(state, {
      key: 'k2',
      question: '请确认 是否保留 30 分钟？',
      draft: 'v4',
      orderType: 'normal',
      paymentState: 'unpaid_confirmed',
      elapsedMinutes: 18,
      reason: 'r2',
      category: 'scope',
    });
    expect(r2.added).toBe(false);
    expect(r2.reason).toBe('duplicate');
    expect(r2.state.items).toHaveLength(1);
    expect(formatAgendaText(r2.state)).toContain('1. 请确认  是否保留 30 分钟？');

    // Empty key or question returns reason='invalid' (distinct from 'duplicate')
    const invalidRes = addAgendaQuestion(state, {
      key: '   ',
      question: '   ',
      draft: 'v3',
      orderType: 'normal',
      paymentState: 'unpaid_confirmed',
      elapsedMinutes: 18,
      reason: 'empty',
      category: 'scope',
    });
    expect(invalidRes.added).toBe(false);
    expect(invalidRes.reason).toBe('invalid');
    expect(invalidRes.state.items).toHaveLength(1);

    const afterRemove = removeAgendaQuestion(r2.state, 'k1');
    expect(afterRemove.items).toHaveLength(0);
    const afterClear = clearAgendaDraft(r2.state, 's2');
    expect(afterClear.snapshotKey).toBe('s2');
    expect(afterClear.items).toHaveLength(0);

    // Component duplicate click + zero fetch + zero storage
    render(
      <CounterExample
        snapshotKey="snap-dedup"
        initialDraft="v3"
        initialOrderType="normal"
        initialPaymentState="unpaid_confirmed"
        initialMinutes={18}
      />,
    );

    const addBtn = screen.getByTestId('ce-add-agenda');
    fireEvent.click(addBtn);
    expect(screen.getByTestId('ce-agenda-count').textContent).toBe('1');
    fireEvent.click(addBtn);
    expect(screen.getByTestId('ce-agenda-count').textContent).toBe('1');
    expect(screen.getByTestId('ce-agenda-dedup-notice').textContent).toContain('自动去重');

    fireEvent.click(screen.getByTestId('ce-clear-agenda'));
    expect(screen.getByTestId('ce-agenda-count').textContent).toBe('0');

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(setItemSpy).not.toHaveBeenCalled();
  });
});
