import type {
  ApiErrorCode,
  ApiErrorEnvelope,
  AppSettings,
  ConnectivityTestRequest,
  ConnectivityTestResponse,
  HealthResponse,
} from '../types/contract';

export type FetchImpl = typeof fetch;

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: ApiErrorCode | string;
  readonly details?: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    code: ApiErrorCode | string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface ApiClientConfig {
  baseUrl: string;
  token: string;
  fetchFn?: FetchImpl;
}

function normalizeBaseUrl(url: string): string {
  return url.replace(/\/+$/, '');
}

async function parseErrorResponse(response: Response): Promise<ApiClientError> {
  const fallbackMessage = `Request failed with HTTP ${response.status}`;
  let code: ApiErrorCode | string =
    response.status === 401
      ? 'UNAUTHORIZED'
      : response.status === 422
        ? 'VALIDATION_ERROR'
        : 'INTERNAL_ERROR';
  let message = fallbackMessage;
  let details: Record<string, unknown> | undefined;

  try {
    const raw = (await response.json()) as Partial<ApiErrorEnvelope> & {
      detail?: string;
    };
    if (raw.error && typeof raw.error === 'object') {
      if (typeof raw.error.code === 'string' && raw.error.code.length > 0) {
        code = raw.error.code;
      }
      if (typeof raw.error.message === 'string' && raw.error.message.length > 0) {
        message = raw.error.message;
      }
      if (raw.error.details && typeof raw.error.details === 'object') {
        details = raw.error.details;
      }
    } else if (typeof raw.detail === 'string') {
      message = raw.detail;
    }
  } catch {
    // Response was not JSON; use fallback
  }

  return new ApiClientError(message, response.status, code, details);
}

export class LocalCoreApiClient {
  private readonly baseUrl: string;
  private readonly token: string;
  private readonly fetchFn: FetchImpl;

  constructor(config: ApiClientConfig) {
    this.baseUrl = normalizeBaseUrl(config.baseUrl);
    this.token = config.token;
    this.fetchFn = config.fetchFn ?? ((input, init) => fetch(input, init));
  }

  async getHealth(): Promise<HealthResponse> {
    return this.request<HealthResponse>('/api/v1/health', {
      method: 'GET',
      requiresAuth: false,
    });
  }

  async getSettings(): Promise<AppSettings> {
    return this.request<AppSettings>('/api/v1/settings', {
      method: 'GET',
      requiresAuth: true,
    });
  }

  async updateSettings(settings: AppSettings): Promise<AppSettings> {
    return this.request<AppSettings>('/api/v1/settings', {
      method: 'PUT',
      requiresAuth: true,
      body: settings,
    });
  }

  async testConnectivity(
    request: ConnectivityTestRequest,
  ): Promise<ConnectivityTestResponse> {
    return this.request<ConnectivityTestResponse>('/api/v1/connectivity/test', {
      method: 'POST',
      requiresAuth: true,
      body: {
        target: request.target,
        ...(request.profile_id ? { profile_id: request.profile_id } : {}),
        timeout_ms: request.timeout_ms ?? 5000,
      },
    });
  }

  private async request<T>(
    endpoint: string,
    options: {
      method: 'GET' | 'PUT' | 'POST';
      requiresAuth: boolean;
      body?: unknown;
    },
  ): Promise<T> {
    const headers: Record<string, string> = {
      Accept: 'application/json',
    };

    if (options.requiresAuth) {
      headers['X-MC-Token'] = this.token;
    }

    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }

    let response: Response;
    try {
      response = await this.fetchFn(`${this.baseUrl}${endpoint}`, {
        method: options.method,
        headers,
        body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      throw new ApiClientError(`Network error: ${msg}`, 0, 'NETWORK_ERROR');
    }

    if (!response.ok) {
      throw await parseErrorResponse(response);
    }

    return (await response.json()) as T;
  }
}
