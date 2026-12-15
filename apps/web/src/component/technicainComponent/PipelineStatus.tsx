import type { PipelineSnapshot } from '../../features/pipelineStatus';

/**
 * Sprint 2 Block 3: real pipeline status for a synced voice recording (upload -> transcription -> extraction).
 * Presentational only: the parent owns data refresh and the retry call. Inline styles match DraftsPage's existing look.
 */
export function PipelineStatus({
  snapshot,
  retrying,
  retryError,
  onRetry,
}: {
  snapshot: PipelineSnapshot;
  retrying: boolean;
  retryError?: string;
  onRetry?: () => void;
}) {
  const colour = snapshot.stage === 'failed' ? 'var(--red)' : snapshot.stage === 'done' ? 'var(--green)' : 'var(--accent)';
  return (
    <div role="status" aria-live="polite" style={{ marginTop: '6px', fontSize: '0.85rem' }}>
      <small style={{ display: 'block', color: colour, fontWeight: 600 }}>
        {snapshot.stage === 'working' ? '⏳ ' : snapshot.stage === 'done' ? '✓ ' : '⚠ '}
        {snapshot.label}
      </small>

      {snapshot.failure && (
        <small style={{ display: 'block', color: 'var(--red)', marginTop: '2px' }}>
          {snapshot.failure.message}
          {!snapshot.failure.retryable ? ' Record a new voice note to try again.' : ''}
        </small>
      )}

      {snapshot.failure?.retryable && onRetry && (
        <button
          type="button"
          className="button-light"
          onClick={onRetry}
          disabled={retrying}
          style={{ minHeight: '34px', padding: '6px 10px', marginTop: '6px' }}
        >
          {retrying ? 'Retrying…' : 'Retry processing'}
        </button>
      )}
      {retryError && (
        <small role="alert" style={{ display: 'block', color: 'var(--red)', marginTop: '2px' }}>
          {retryError}
        </small>
      )}

      {snapshot.transcript && (
        <div style={{ marginTop: '4px' }}>
          <small style={{ display: 'block', color: 'var(--accent)' }}>
            Transcript{snapshot.language ? ` (${snapshot.language})` : ''}: {snapshot.transcript}
          </small>
        </div>
      )}

      {snapshot.extraction && (
        <dl style={{ margin: '6px 0 0', display: 'grid', gridTemplateColumns: 'max-content 1fr', gap: '2px 10px' }}>
          {snapshot.extraction.fields.map((f) => (
            <div key={f.key} style={{ display: 'contents' }}>
              <dt style={{ color: 'var(--muted)' }}>{f.label}</dt>
              <dd style={{ margin: 0 }}>
                {f.value ?? <em style={{ color: 'var(--muted)' }}>Not mentioned</em>}
                {f.uncertain ? <span style={{ color: 'var(--amber)', marginLeft: '6px' }}>(unclear, please check)</span> : null}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
