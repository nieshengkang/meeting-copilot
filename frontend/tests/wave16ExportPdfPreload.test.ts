// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { IPC_CHANNELS } from '../electron/types';

const electronMocks = vi.hoisted(() => ({
  exposeInMainWorld: vi.fn(),
  invoke: vi.fn(),
  on: vi.fn(),
  removeListener: vi.fn(),
}));

vi.mock('electron', () => ({
  contextBridge: { exposeInMainWorld: electronMocks.exposeInMainWorld },
  ipcRenderer: {
    invoke: electronMocks.invoke,
    on: electronMocks.on,
    removeListener: electronMocks.removeListener,
  },
}));

describe('preload — exportSummaryPdf bridge (M16-FE-001)', () => {
  it('exposes exportSummaryPdf on window.copilotBridge and invokes the EXPORT_SUMMARY_PDF channel', async () => {
    await import('../electron/preload');

    expect(electronMocks.exposeInMainWorld).toHaveBeenCalledWith(
      'copilotBridge',
      expect.any(Object),
    );
    const bridge = electronMocks.exposeInMainWorld.mock.calls[0][1] as {
      exportSummaryPdf: (req: unknown) => Promise<unknown>;
    };
    expect(bridge.exportSummaryPdf).toBeTypeOf('function');

    electronMocks.invoke.mockResolvedValue({ canceled: false, filePath: 'C:\\纪要.pdf' });
    const req = { html: '<html></html>', suggestedFilename: '纪要.pdf' };

    await expect(bridge.exportSummaryPdf(req)).resolves.toEqual({
      canceled: false,
      filePath: 'C:\\纪要.pdf',
    });
    expect(electronMocks.invoke).toHaveBeenCalledWith(IPC_CHANNELS.EXPORT_SUMMARY_PDF, req);
    expect(IPC_CHANNELS.EXPORT_SUMMARY_PDF).toBe('copilot:export-summary-pdf');
  });
});
