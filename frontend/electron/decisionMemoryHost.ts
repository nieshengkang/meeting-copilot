import { randomBytes } from 'node:crypto';
import { allowed, type Action, type Change, type DecisionMemory, type Labels, type List, type Page,
  type Result, type Row, type Selection, type Source, type State, type Target, type Version, type View } from './decisionMemoryTypes';
import type { Wire } from './decisionMemoryWire';

type Evidence = Source & {
  title: string | null; started_at: string | null; speaker_name: string | null; valid: boolean; text: string | null; start_ms: number;
};
export type Preview = {
  action: Action; target: Target | null; labels: Labels; previous: Evidence | null; source: Evidence | null; impact: string;
};
export type CleanupRow = { item_ref: string; labels: Labels; state: State; confirmed_at: string; state_at: string };
export interface TrustedDialogs {
  authorize(): Promise<boolean>;
  choose(rows: CleanupRow[], more: boolean, deadline: number): Promise<number | 'next' | 'cancel'>;
  review(preview: Preview | (CleanupRow & { impact: string }), deadline: number): Promise<boolean>;
  close(): void;
}
interface Session {
  generation: string; selection: Selection; view: View; epoch: string; cursor: string | null;
  rows: Row[]; operation?: string;
}
type Ticket = {
  operation_id: string; preview_id: string; expires_in_s: number; epoch: string;
  preview: Preview | (CleanupRow & { impact: string });
};
const nonce = () => randomBytes(16).toString('hex');
const handle = (value: string) => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value);
const valid = (value: unknown) => { if (!value) throw Error(); };

export class DecisionHost implements DecisionMemory {
  private session?: Session;
  private flight?: symbol;
  private dispose?: () => void;

  constructor(private wire: Wire, private dialogs: TrustedDialogs, private live: () => boolean) {}

  reset() {
    this.session = undefined;
    this.flight = undefined;
    this.dispose?.();
    this.dispose = undefined;
    this.dialogs.close();
  }

  private run<T>(method: keyof DecisionMemory, input: unknown, task: (check: () => void) => Promise<T>): Promise<T> {
    if (!this.live() || !allowed(method, input) || this.flight) throw Error();
    const key = this.flight = Symbol();
    const check = () => valid(this.live() && this.flight === key);
    return task(check).then(result => { check(); return result; }).finally(() => {
      if (this.flight === key) this.flight = undefined;
    });
  }

  private current(input: { page_generation: string }) {
    if (!this.session || this.session.generation !== input.page_generation) throw Error();
    return this.session;
  }

  async cancel(input: { page_generation: string }) {
    valid(this.live() && allowed('cancel', input));
    this.current(input);
    // Local invalidation only. An in-flight commit can still have succeeded.
    this.reset();
  }

  async list(input: List): Promise<Page> {
    return this.run('list', input, async check => {
      const page: Session = 'selection' in input
        ? { ...input, generation: nonce(), epoch: '', cursor: null, rows: [] }
        : this.current(input);
      if ('selection' in input) this.session = undefined;
      else valid(page.cursor);
      const response = await this.wire.post<{ epoch: string; items: Row[]; next_cursor: string | null }>('list', {
        selection: page.selection, view: page.view, ...(page.cursor && { cursor: page.cursor }),
      });
      check();
      valid(!page.epoch || response.epoch === page.epoch);
      page.epoch = response.epoch;
      page.cursor = response.next_cursor;
      page.rows.push(...response.items);
      this.session = page;
      return { page_generation: page.generation, epoch: page.epoch, items: response.items, more: !!page.cursor };
    });
  }

  async detail(input: { page_generation: string; decision_id: string }) {
    return this.run('detail', input, async () => {
      const page = this.current(input);
      valid(page.rows.some(r => r.decision_id === input.decision_id));
      const response = await this.wire.post<{ epoch: string; versions: Version[] }>('detail', {
        selection: page.selection, decision_id: input.decision_id, epoch: page.epoch,
      });
      valid(response.epoch === page.epoch);
      return response.versions;
    });
  }

  private async prepare(body: object, epoch: string, action: Action, check: () => void, page?: Session, deadline = Infinity): Promise<Result> {
    const before = performance.now();
    const ticket = await this.wire.post<Ticket>('prepare', body);
    const { operation_id, preview_id, preview } = ticket;
    const pair = { operation_id, preview_id };
    valid(handle(operation_id) && handle(preview_id));
    let sent = false;
    const cancel = () => { void this.wire.post('cancel', pair).catch(() => {}); };
    const prior = this.dispose;
    const dispose = () => { cancel(); prior?.(); };
    try {
      check();
      this.dispose = dispose;
      valid(epoch === ticket.epoch && ticket.expires_in_s > 0 && ticket.expires_in_s <= 120);
      if (page) valid('action' in preview && preview.action === action);
      else valid('item_ref' in preview && preview.item_ref === (body as CleanupRow).item_ref);
      const expires = Math.min(deadline, before + ticket.expires_in_s * 1000);
      if (performance.now() >= expires || !await this.dialogs.review(preview, expires)) return 'cancelled';
      check();
      if (performance.now() >= expires) return 'cancelled';
      this.dispose = prior;
      if (page) {
        page.operation = action === 'forget' ? undefined : operation_id;
        page.cursor = null;
      }
      sent = true;
      const result = await this.wire.post<{ operation_id: string; outcome: string }>('commit', pair);
      if (result.operation_id !== operation_id || result.outcome !== ({
        confirm: 'current', revise: 'current', reconfirm: 'current', revoke: 'revoked', withdraw: 'withdrawn', forget: 'forgotten',
      })[action]) return 'unknown';
      return 'committed';
    } catch {
      if (sent) return 'unknown';
      throw Error();
    } finally {
      if (this.dispose === dispose) this.dispose = prior;
      if (!sent && this.live()) cancel();
    }
  }

  async requestChange(input: Change) {
    return this.run('requestChange', input, async check => {
      const page = this.current(input);
      const { action, target, source, labels } = input;
      if (target) valid(target.epoch === page.epoch && page.rows.some(r =>
        r.decision_id === target.decision_id && r.revision === target.revision &&
        (r.state === 'archived' ? 'superseded' : r.state) === target.state));
      const digest = source && await this.wire.digest(page.selection, input);
      check();
      return this.prepare({
        selection: page.selection, action, ...(labels && { labels }), ...(target && { target }),
        ...(source && { source, input_digest: digest }),
      }, page.epoch, action, check, page);
    });
  }

  async checkResult(input: { page_generation: string }): Promise<Result> {
    return this.run<Result>('checkResult', input, async () => {
      const page = this.current(input);
      if (!page.operation) return 'unknown';
      const result = await this.wire.post<{ status: string }>('result', { selection: page.selection, operation_id: page.operation });
      return result.status === 'committed' ? 'committed' : 'unknown';
    });
  }

  async openCleanup(): Promise<'closed' | 'refresh'> {
    return this.run<'closed' | 'refresh'>('openCleanup', undefined, async check => {
      if (!await this.dialogs.authorize()) return 'closed';
      check();
      const selection = { mode: 'cleanup', cleanup_id: nonce() };
      const deadline = performance.now() + 120000;
      const logout = () => { void this.wire.post('cancel', { selection }).catch(() => {}); };
      this.dispose = logout;
      let cursor: string | null = null;
      let epoch: string | undefined;
      try {
        do {
          check();
          const response: { items: CleanupRow[]; next_cursor: string | null; epoch: string } =
            await this.wire.post('list', { selection, view: 'cleanup', ...(cursor && { cursor }) });
          check();
          valid(!epoch || epoch === response.epoch);
          epoch = response.epoch;
          cursor = response.next_cursor;
          if (performance.now() >= deadline) break;
          const choice = await this.dialogs.choose(response.items, !!cursor, deadline);
          check();
          if (choice === 'cancel' || performance.now() >= deadline) break;
          if (choice === 'next') continue;
          const { item_ref } = response.items[choice];
          const result = await this.prepare({ selection, action: 'forget', epoch, item_ref }, epoch, 'forget', check, undefined, deadline);
          return result === 'cancelled' ? 'closed' : 'refresh';
        } while (cursor);
        return 'closed';
      } finally {
        if (this.dispose === logout) { this.dispose = undefined; logout(); }
      }
    });
  }
}
