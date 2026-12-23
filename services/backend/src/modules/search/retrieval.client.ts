import type {
  RetrievalEmbedRequest,
  RetrievalHit,
  RetrievalNextCheckRequest,
  RetrievalNextCheckResponse,
  RetrievalSearchRequest,
  RetrievalSearchResponse,
} from './search.types';

export interface RetrievalClient {
  searchSimilar(req: RetrievalSearchRequest): Promise<RetrievalSearchResponse>;
  embedCase(req: RetrievalEmbedRequest): Promise<{ indexed: boolean }>;
  suggestNextCheck(req: RetrievalNextCheckRequest): Promise<RetrievalNextCheckResponse | null>;
}

/** Raised when the Python retrieval service is unreachable, times out, or returns invalid output. */
export class RetrievalUnavailableError extends Error {}

export class HttpRetrievalClient implements RetrievalClient {
  private readonly opts: { baseUrl: string; timeoutMs: number; internalToken: string | null };

  constructor(opts: { baseUrl: string; timeoutMs: number; internalToken: string | null }) {
    this.opts = opts;
  }

  private headers(): Record<string, string> {
    return {
      'Content-Type': 'application/json',
      ...(this.opts.internalToken ? { 'X-Internal-Token': this.opts.internalToken } : {}),
    };
  }

  private async postJson<T>(path: string, body: unknown): Promise<T> {
    let res: Response;
    try {
      res = await fetch(`${this.opts.baseUrl}${path}`, {
        method: 'POST',
        headers: this.headers(),
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(this.opts.timeoutMs),
      });
    } catch (err) {
      throw new RetrievalUnavailableError(
        `Retrieval service unavailable: ${(err as Error)?.name || 'network error'}`,
      );
    }

    if (!res.ok) {
      throw new RetrievalUnavailableError(`Retrieval HTTP ${res.status}`);
    }

    try {
      return (await res.json()) as T;
    } catch {
      throw new RetrievalUnavailableError('Retrieval returned invalid JSON');
    }
  }

  async searchSimilar(req: RetrievalSearchRequest): Promise<RetrievalSearchResponse> {
    const raw = await this.postJson<Record<string, unknown>>('/internal/retrieval/search', req);
    const items = Array.isArray(raw?.matches)
      ? raw.matches
      : Array.isArray(raw?.results)
        ? raw.results
        : Array.isArray(raw?.items)
          ? raw.items
          : [];
    const matches: RetrievalHit[] = items
      .filter((x: any): x is Record<string, unknown> => Boolean(x && typeof x.case_id === 'string'))
      .map((x, idx) => ({
        case_id: String(x.case_id).toLowerCase(),
        similarity_score: typeof x.similarity_score === 'number' ? x.similarity_score : undefined,
        rank: idx + 1,
        relaxed: typeof x.relaxed === 'boolean' ? x.relaxed : undefined,
      }));
    return { matches, relaxed: raw?.relaxed === true };
  }

  async embedCase(req: RetrievalEmbedRequest): Promise<{ indexed: boolean }> {
    const raw = await this.postJson<Record<string, unknown>>('/internal/retrieval/embed-case', {
      organization_id: req.organizationId,
      case_id: req.caseId,
    });
    return { indexed: raw?.indexed !== false };
  }

  async suggestNextCheck(req: RetrievalNextCheckRequest): Promise<RetrievalNextCheckResponse | null> {
    const raw = await this.postJson<Record<string, unknown>>('/internal/retrieval/next-check', req);
    if (!raw || typeof raw !== 'object') return null;
    return raw as RetrievalNextCheckResponse;
  }
}
