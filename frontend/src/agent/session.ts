/**
 * Wave 28 Batch II client session & generation controller (M28-FE-001).
 *
 * Guarantees (HTTP.md §1–§2):
 * - CSPRNG 16-byte lowercase 32-hex `X-MC-Agent-Session`, kept in memory only.
 * - Strictly monotonic `generation` in 1..2_147_483_647; rotates session on wrap.
 * - Single-operation 30s AbortController deadline with explicit cancellation.
 */

export const MAX_AGENT_GENERATION = 2_147_483_647;
export const AGENT_OP_TIMEOUT_MS = 30_000;

export function createAgentSessionId(): string {
  const bytes = new Uint8Array(16);
  const cryptoObj = globalThis.crypto;
  if (!cryptoObj || typeof cryptoObj.getRandomValues !== 'function') {
    throw new Error('Secure random source unavailable for Wave 28 session');
  }
  cryptoObj.getRandomValues(bytes);
  let hex = '';
  for (let i = 0; i < bytes.length; i += 1) {
    hex += bytes[i]!.toString(16).padStart(2, '0');
  }
  return hex;
}

export interface AgentOperationHandle {
  sessionId: string;
  generation: number;
  signal: AbortSignal;
  isCurrent: () => boolean;
  finish: () => void;
  abort: () => void;
}

export class AgentSessionController {
  private currentSessionId: string;
  private currentGeneration = 0;
  private activeAbort: AbortController | null = null;
  private activeTimer: ReturnType<typeof setTimeout> | null = null;
  private readonly timeoutMs: number;
  private readonly onTimeout?: (generation: number) => void;

  constructor(options?: {
    timeoutMs?: number;
    onTimeout?: (generation: number) => void;
    initialSessionId?: string;
  }) {
    this.timeoutMs = options?.timeoutMs ?? AGENT_OP_TIMEOUT_MS;
    this.onTimeout = options?.onTimeout;
    this.currentSessionId = options?.initialSessionId ?? createAgentSessionId();
  }

  get sessionId(): string {
    return this.currentSessionId;
  }

  get generation(): number {
    return this.currentGeneration;
  }

  isCurrent(sessionId: string, generation: number): boolean {
    return this.currentSessionId === sessionId && this.currentGeneration === generation;
  }

  private clearActiveTimer(): void {
    if (this.activeTimer !== null) {
      clearTimeout(this.activeTimer);
      this.activeTimer = null;
    }
  }

  abortActive(): void {
    this.clearActiveTimer();
    if (this.activeAbort !== null) {
      this.activeAbort.abort();
      this.activeAbort = null;
    }
  }

  /** Advance monotonic generation and cancel any prior in-flight operation. */
  beginOperation(): AgentOperationHandle {
    this.abortActive();
    if (this.currentGeneration >= MAX_AGENT_GENERATION) {
      this.currentSessionId = createAgentSessionId();
      this.currentGeneration = 1;
    } else {
      this.currentGeneration += 1;
    }

    const sessionId = this.currentSessionId;
    const generation = this.currentGeneration;
    const controller = new AbortController();
    this.activeAbort = controller;

    this.activeTimer = setTimeout(() => {
      if (this.activeAbort === controller) {
        this.activeAbort = null;
        this.activeTimer = null;
        controller.abort();
        this.onTimeout?.(generation);
      }
    }, this.timeoutMs);

    const finish = () => {
      if (this.activeAbort === controller) {
        this.clearActiveTimer();
        this.activeAbort = null;
      }
    };

    const abort = () => {
      if (this.activeAbort === controller) {
        this.clearActiveTimer();
        this.activeAbort = null;
      }
      controller.abort();
    };

    return {
      sessionId,
      generation,
      signal: controller.signal,
      isCurrent: () => !controller.signal.aborted && this.isCurrent(sessionId, generation),
      finish,
      abort,
    };
  }

  /** Invalidate current generation immediately so late responses cannot apply. */
  invalidate(): void {
    this.abortActive();
    if (this.currentGeneration >= MAX_AGENT_GENERATION) {
      this.currentSessionId = createAgentSessionId();
      this.currentGeneration = 0;
    } else {
      this.currentGeneration += 1;
    }
  }

  /** Destroy and rotate session identity (called on workspace exit / cleanup). */
  resetSession(): void {
    this.abortActive();
    this.currentSessionId = createAgentSessionId();
    this.currentGeneration = 0;
  }
}
