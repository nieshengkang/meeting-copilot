import { describe, expect, it, vi } from 'vitest';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

function mockJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('LocalCoreApiClient', () => {
  const token = 'a'.repeat(64);
  const baseUrl = 'http://127.0.0.1:54321';

  it('calls GET /api/v1/health without X-MC-Token header', async () => {
    const fetchMock = vi.fn(async () =>
      mockJsonResponse({ status: 'ok', version: '0.1.0', uptime_ms: 420 }),
    );
    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const health = await client.getHealth();
    expect(health).toEqual({ status: 'ok', version: '0.1.0', uptime_ms: 420 });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${baseUrl}/api/v1/health`);
    expect(init.method).toBe('GET');
    expect((init.headers as Record<string, string>)['X-MC-Token']).toBeUndefined();
  });

  it('attaches X-MC-Token on GET and PUT /api/v1/settings', async () => {
    const fetchMock = vi.fn(async () => mockJsonResponse(DEFAULT_APP_SETTINGS));
    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    await client.getSettings();
    await client.updateSettings(DEFAULT_APP_SETTINGS);

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [, getInit] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const [putUrl, putInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];

    expect((getInit.headers as Record<string, string>)['X-MC-Token']).toBe(token);
    expect(putUrl).toBe(`${baseUrl}/api/v1/settings`);
    expect(putInit.method).toBe('PUT');
    expect((putInit.headers as Record<string, string>)['X-MC-Token']).toBe(token);
  });

  it('sends connectivity test payload and parses is_mock flag', async () => {
    const fetchMock = vi.fn(async () =>
      mockJsonResponse({
        target: 'llm',
        provider: 'mock',
        ok: true,
        latency_ms: 8,
        message: 'Mock LLM provider ready (not real remote API)',
        is_mock: true,
      }),
    );
    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const result = await client.testConnectivity({
      target: 'llm',
      profile_id: 'default-mock',
      timeout_ms: 5000,
    });

    expect(result.ok).toBe(true);
    expect(result.is_mock).toBe(true);
    expect(result.provider).toBe('mock');

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${baseUrl}/api/v1/connectivity/test`);
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>)['X-MC-Token']).toBe(token);
    expect(JSON.parse(String(init.body))).toEqual({
      target: 'llm',
      profile_id: 'default-mock',
      timeout_ms: 5000,
    });
  });

  it('parses Contract 01 structured error responses (401 UNAUTHORIZED, 502 PROVIDER_AUTH_FAILED)', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: 'UNAUTHORIZED',
              message: 'Invalid or missing auth token',
              details: { reason: 'mismatch' },
            },
          },
          401,
        ),
      )
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: 'PROVIDER_AUTH_FAILED',
              message: 'Upstream API key rejected',
              details: { provider: 'deepseek' },
            },
          },
          502,
        ),
      );

    const client = new LocalCoreApiClient({ baseUrl, token: 'bad-token', fetchFn: fetchMock });

    await expect(client.getSettings()).rejects.toMatchObject({
      name: 'ApiClientError',
      status: 401,
      code: 'UNAUTHORIZED',
      message: 'Invalid or missing auth token',
      details: { reason: 'mismatch' },
    });

    try {
      await client.testConnectivity({ target: 'llm', profile_id: 'deepseek-1' });
      expect.fail('Expected ApiClientError');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiClientError);
      const apiErr = err as ApiClientError;
      expect(apiErr.status).toBe(502);
      expect(apiErr.code).toBe('PROVIDER_AUTH_FAILED');
      expect(apiErr.message).toBe('Upstream API key rejected');
    }
  });

  it('wraps network errors as ApiClientError with NETWORK_ERROR code', async () => {
    const fetchMock = vi.fn(async () => {
      throw new TypeError('Failed to fetch');
    });
    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    await expect(client.getSettings()).rejects.toMatchObject({
      status: 0,
      code: 'NETWORK_ERROR',
    });
  });
});
