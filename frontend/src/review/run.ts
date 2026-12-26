import type { Report } from './report';
import { ScopeError, type ReviewSnapshot } from './sources';

export function runAnalysis(snapshot: ReviewSnapshot, signal: AbortSignal): Promise<Report> {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const worker = new Worker(new URL('./engine.worker.ts', import.meta.url), { type: 'module' });
    const timer = setTimeout(() => {
      cleanup();
      reject(new ScopeError('本地分析超时，请缩小资料范围再试。'));
    }, 30_000);
    const cleanup = () => {
      clearTimeout(timer);
      worker.terminate();
      signal.removeEventListener('abort', cancel);
    };
    const cancel = () => {
      cleanup();
      reject(signal.reason);
    };
    signal.addEventListener('abort', cancel, { once: true });
    worker.onmessage = (event: MessageEvent<Report | null>) => {
      cleanup();
      if (event.data) resolve(event.data);
      else reject(new ScopeError('结果过大或未能核对分析结果与出处，请缩小资料范围后重试。'));
    };
    worker.onerror = event => {
      event.preventDefault();
      cleanup();
      reject(new ScopeError('本地分析未能运行，请稍后重试。'));
    };
    try {
      worker.postMessage(snapshot);
    } catch (error) {
      cleanup();
      reject(error);
    }
  });
}
