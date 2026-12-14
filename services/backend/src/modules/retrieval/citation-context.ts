import { createHmac, timingSafeEqual } from 'node:crypto';
import { badRequest } from '../../http/errors';
import type { AuthContext } from '../../middleware/auth';

// The route can be opened directly for background reading. Only a server-issued strict hit
// can carry the originating search context forward to its non-intrusive historical steps.
export class CitationContext {
  constructor(private readonly secret: string) {}

  private signature(ctx: AuthContext, id: string, encoded: string) {
    return createHmac('sha256', this.secret)
      .update(JSON.stringify(['strict-citation-v1', ctx.organizationId, ctx.userId, id, encoded])).digest();
  }

  issue(ctx: AuthContext, id: string, equipment: string, subsystem: number): string {
    const encoded = Buffer.from(JSON.stringify([equipment, subsystem, Date.now() + 15 * 60_000])).toString('base64url');
    return encoded + '.' + this.signature(ctx, id, encoded).toString('base64url');
  }

  read(ctx: AuthContext, id: string, token: string): [string, number] {
    const invalid = () => badRequest('INVALID_QUERY', 'Search again to refresh the citation context.');
    if (token.length > 2048 || !/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{43}$/.test(token)) throw invalid();
    const [encoded, signature] = token.split('.');
    if (!timingSafeEqual(this.signature(ctx, id, encoded), Buffer.from(signature, 'base64url'))) throw invalid();
    const [equipment, subsystem, expires] = JSON.parse(Buffer.from(encoded, 'base64url').toString('utf8'));
    if (expires <= Date.now()) throw invalid();
    return [equipment, subsystem];
  }
}
