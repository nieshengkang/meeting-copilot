import { describe, expect, it, vi } from 'vitest';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';

const token = 'a'.repeat(64);
const baseUrl = 'http://127.0.0.1:54321';

interface RecordedCall {
  url: string;
  method: string;
  headers: Headers;
}

function errorRes(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ error: { code, message } }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('LocalCoreApiClient — Wave 16 multi-format export (Contract 05 §3.1 / §3.2)', () => {
  it('exports summary as DOCX / HTML with explicit format query, token header and UTF-8 filename', async () => {
    const calls: RecordedCall[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({
        url,
        method: init?.method ?? 'GET',
        headers: new Headers(init?.headers),
      });

      if (url.includes('format=docx')) {
        return new Response(new Uint8Array([0x50, 0x4b, 0x03, 0x04]), {
          status: 200,
          headers: {
            'Content-Type':
              'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            'Content-Disposition':
              "attachment; filename=\"mtg_1-summary.docx\"; filename*=UTF-8''%E4%BC%9A%E8%AE%AE%E7%BA%AA%E8%A6%81.docx",
          },
        });
      }

      return new Response('<!doctype html><html><body><h1>会议纪要</h1></body></html>', {
        status: 200,
        headers: {
          'Content-Type': 'text/html; charset=utf-8',
          'Content-Disposition':
            "attachment; filename=\"mtg_1-summary.html\"; filename*=UTF-8''%E4%BC%9A%E8%AE%AE%E7%BA%AA%E8%A6%81.html",
        },
      });
    });

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const docx = await client.exportMeetingSummary('mtg_1', 'docx');
    expect(calls[0].url).toBe(`${baseUrl}/api/v1/meetings/mtg_1/summary/export?format=docx`);
    expect(calls[0].method).toBe('GET');
    expect(calls[0].headers.get('X-MC-Token')).toBe(token);
    expect(calls[0].headers.get('Accept')).toContain(
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    );
    expect(docx.filename).toBe('会议纪要.docx');
    expect(docx.contentType).toBe(
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    );
    expect(docx.blob.size).toBe(4);
    expect(docx.blob.type).toBe(
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    );

    const html = await client.exportMeetingSummary('mtg_1', 'html');
    expect(calls[1].url).toBe(`${baseUrl}/api/v1/meetings/mtg_1/summary/export?format=html`);
    expect(html.filename).toBe('会议纪要.html');
    expect(html.blob.type).toBe('text/html; charset=utf-8');

    const htmlText = await client.exportMeetingSummaryHtml('mtg_1');
    expect(calls[2].url).toBe(`${baseUrl}/api/v1/meetings/mtg_1/summary/export?format=html`);
    expect(htmlText.html).toBe('<!doctype html><html><body><h1>会议纪要</h1></body></html>');
    expect(htmlText.filename).toBe('会议纪要.html');

    // Default format is `md` (Contract 05 §3.1: optional query, fully backward compatible)
    await client.exportMeetingSummary('mtg_1');
    expect(calls[3].url).toBe(`${baseUrl}/api/v1/meetings/mtg_1/summary/export?format=md`);
  });

  it('exports transcript as SRT / VTT with channel filter, encoded meeting id and extension enforcement', async () => {
    const calls: RecordedCall[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, method: init?.method ?? 'GET', headers: new Headers(init?.headers) });

      if (url.includes('format=vtt')) {
        return new Response('WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n产品-张三：积分改为滚动12个月。', {
          status: 200,
          headers: {
            'Content-Type': 'text/vtt; charset=utf-8',
            'Content-Disposition': 'attachment; filename="mtg_1-transcript.vtt"',
          },
        });
      }

      // Server filename without extension -> client enforces `.srt`
      // (header values must stay ASCII: non-ASCII names go through `filename*=UTF-8''`)
      return new Response('1\n00:00:01,000 --> 00:00:03,000\n产品-张三：积分改为滚动12个月。', {
        status: 200,
        headers: {
          'Content-Type': 'text/plain; charset=utf-8',
          'Content-Disposition': `attachment; filename="mtg_1-transcript"; filename*=UTF-8''${encodeURIComponent('会员积分V3评审-转写')}`,
        },
      });
    });

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const srt = await client.exportMeetingTranscript('mtg 1/..', 'srt', 'mic');
    expect(calls[0].url).toBe(
      `${baseUrl}/api/v1/meetings/mtg%201%2F../transcript/export?format=srt&channel=mic`,
    );
    expect(calls[0].headers.get('X-MC-Token')).toBe(token);
    expect(srt.filename).toBe('会员积分V3评审-转写.srt');
    expect(srt.contentType).toBe('text/plain; charset=utf-8');
    expect(srt.blob.size).toBeGreaterThan(0);

    const vtt = await client.exportMeetingTranscript('mtg_1', 'vtt');
    expect(calls[1].url).toBe(
      `${baseUrl}/api/v1/meetings/mtg_1/transcript/export?format=vtt&channel=all`,
    );
    expect(vtt.filename).toBe('mtg_1-transcript.vtt');
    expect(vtt.blob.type).toBe('text/vtt; charset=utf-8');
  });

  it('maps export errors to ApiClientError codes (404 TRANSCRIPT_NOT_FOUND / 400 VALIDATION_ERROR / network)', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/transcript/export')) {
        return errorRes(404, 'TRANSCRIPT_NOT_FOUND', '该会议没有可导出的转写');
      }
      if (url.includes('format=docx')) {
        return errorRes(400, 'VALIDATION_ERROR', '不支持的导出格式');
      }
      throw new TypeError('Failed to fetch');
    });

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    await expect(client.exportMeetingTranscript('mtg_1', 'srt')).rejects.toMatchObject({
      name: 'ApiClientError',
      status: 404,
      code: 'TRANSCRIPT_NOT_FOUND',
      message: '该会议没有可导出的转写',
    });

    await expect(client.exportMeetingSummary('mtg_1', 'docx')).rejects.toBeInstanceOf(
      ApiClientError,
    );
    await expect(client.exportMeetingSummary('mtg_1', 'docx')).rejects.toMatchObject({
      status: 400,
      code: 'VALIDATION_ERROR',
    });

    await expect(client.exportMeetingSummaryHtml('mtg_1')).rejects.toMatchObject({
      status: 0,
      code: 'NETWORK_ERROR',
    });
  });

  it('keeps exportMeetingSummaryMarkdown backward compatible (text content + server filename)', async () => {
    const fetchMock = vi.fn(async () => {
      return new Response('# 会议纪要：积分V3\n\n## 1. 会议信息\n...', {
        status: 200,
        headers: {
          'Content-Type': 'text/markdown; charset=utf-8',
          'Content-Disposition':
            "attachment; filename=\"fallback.md\"; filename*=UTF-8''%E4%BC%9A%E8%AE%AE%E7%BA%AA%E8%A6%81.md",
        },
      });
    });

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });
    const exported = await client.exportMeetingSummaryMarkdown('mtg_1');

    expect(fetchMock).toHaveBeenCalledWith(
      `${baseUrl}/api/v1/meetings/mtg_1/summary/export`,
      expect.objectContaining({ method: 'GET' }),
    );
    expect(exported.filename).toBe('会议纪要.md');
    expect(exported.content).toContain('## 1. 会议信息');
    expect(exported.contentType).toBe('text/markdown; charset=utf-8');
  });
});
