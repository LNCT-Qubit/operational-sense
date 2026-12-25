import type { SearchMatchItem, SearchSimilarResponse } from '../../api/search';
import { normalizeSubsystem, resolveEquipmentClass } from '../../data/equipmentTaxonomy';
import { evidenceBadgeClass } from '../../features/sprint3Guards';
import { Icon } from '../../component/technicainComponent/Icons';

function collectSignals(item: SearchMatchItem, fallbackClassId: string): string[] {
  const cls = resolveEquipmentClass(item.equipment_class_id || fallbackClassId);
  const sub = normalizeSubsystem(item.equipment_class_id, item.subsystem_name ?? undefined);
  return [
    cls ? `${cls.id} · ${cls.name}` : item.equipment_class_id,
    item.model_designation ? `Model: ${item.model_designation}` : null,
    sub ? `${sub.code} · ${sub.name}` : item.subsystem_name,
    item.component_name,
    item.operating_status,
    item.observed_outcome,
  ].filter((v): v is string => Boolean(v && v.trim()));
}

export function MatchesPage({
  equipmentClassId,
  subsystem,
  symptom,
  online,
  loading,
  error,
  response,
  onRetrySearch,
  onBackToReview,
  onSkipToResolution,
  onStartTroubleshoot,
}: {
  equipmentClassId: string;
  subsystem: string;
  symptom: string;
  online: boolean;
  loading: boolean;
  error: string | null;
  response: SearchSimilarResponse | null;
  onRetrySearch: () => void;
  onBackToReview: () => void;
  onSkipToResolution: () => void;
  onStartTroubleshoot: () => void;
}) {
  const cls = resolveEquipmentClass(equipmentClassId);
  const subOption = normalizeSubsystem(equipmentClassId, subsystem);
  const matches = response?.matches ?? [];
  const hasNoEvidence = !loading && !error && (response?.no_evidence === true || matches.length === 0);

  return (
    <section className="panel technician-flow-panel">
      <div className="section-heading">
        <div>
          <span className="eyebrow">STEP 4 OF 6 · HYBRID EVIDENCE RETRIEVAL</span>
          <h2>Similar Verified Cases</h2>
          <p>Review verified past failures matching your asset context before testing hypotheses.</p>
        </div>
        <span className="review-badge">
          {matches.length > 0 ? `${matches.length} Verified Match${matches.length === 1 ? '' : 'es'}` : 'Evidence Check'}
        </span>
      </div>

      <div className="safety-banner" role="note">
        <Icon name="alert" />
        <span>
          <strong>Similarity ≠ Diagnosis.</strong> These verified historical cases resemble your observation on available
          signals. Review past evidence and verified outcomes before proceeding.
        </span>
      </div>

      <div className="pill-row" style={{ marginBottom: '14px' }}>
        <span className="meta-pill">Asset: {cls ? `${cls.id} (${cls.name})` : equipmentClassId || 'Auto-detect'}</span>
        <span className="meta-pill">
          Subsystem: {subOption ? `${subOption.code} · ${subOption.name}` : subsystem || 'All Subsystems'}
        </span>
        <span className="meta-pill">Quarantine: Verified Only</span>
        {response?.stage1_filter_applied.relaxed && (
          <span className="meta-pill">Relaxed Lane (Class Match)</span>
        )}
        {response?.collision_detected && (
          <span className="evidence-pill limited">Symptom Collision Detected</span>
        )}
      </div>

      {symptom && (
        <div className="review-note" style={{ marginTop: 0, marginBottom: '14px' }}>
          <Icon name="search" />
          <span><strong>Active Symptom Query:</strong> {symptom}</span>
        </div>
      )}

      {loading ? (
        <p className="storage-hint" role="status">
          Searching historical cases...
        </p>
      ) : error ? (
        <div className="field-error" role="alert" style={{ marginBottom: '14px' }}>
          <div>{error}</div>
          {online && (
            <button
              type="button"
              className="button-light"
              style={{ marginTop: '10px', minHeight: '34px' }}
              onClick={onRetrySearch}
            >
              <Icon name="refresh" /> Retry Search
            </button>
          )}
        </div>
      ) : hasNoEvidence ? (
        <div className="empty-state compact" style={{ border: '1px solid var(--line)', borderRadius: '10px' }}>
          <span className="empty-icon"><Icon name="database" /></span>
          <h3>No verified historical evidence found</h3>
          <span className="evidence-pill none" style={{ marginBottom: '6px' }}>
            Evidence unavailable
          </span>
          <p>
            {response?.no_evidence_message ||
              'No matching result found. Evidence unavailable for this observation under verified cases. Follow normal plant SOP, consult a supervisor before intrusive checks, or skip to Resolution.'}
          </p>
        </div>
      ) : (
        <div style={{ display: 'grid', gap: '12px' }}>
          {matches.map((m) => (
            <article className="match-card" key={m.case_id}>
              <div className="match-card-head">
                <div>
                  <strong style={{ fontSize: '14px' }}>
                    #{m.match_rank} · {m.case_title || m.confirmed_cause || m.primary_suspected_cause || m.case_reference}
                  </strong>
                  <div style={{ marginTop: '2px', color: 'var(--muted)', fontSize: '11px' }}>
                    Case Ref: {m.case_reference}
                    {m.model_designation ? ` · Model: ${m.model_designation}` : ''}
                    {m.stage1_match === 'relaxed' ? ' · Class-level match' : ' · Exact subsystem match'}
                  </div>
                </div>
                <div className="pill-row">
                  <span className={evidenceBadgeClass(m.evidence_strength)}>
                    {m.evidence_strength} Evidence
                  </span>
                  <span className="meta-pill">
                    {m.confirmed_count} Confirmed / {m.rejected_count} Rejected
                  </span>
                  {m.is_synthetic && <span className="meta-pill">Synthetic Demo</span>}
                </div>
              </div>

              <div className="pill-row">
                {collectSignals(m, equipmentClassId).map((sig) => (
                  <span className="meta-pill" key={`${m.case_id}-${sig}`}>{sig}</span>
                ))}
              </div>

              <p>{m.symptom_text}</p>

              {(m.confirmed_cause || m.primary_suspected_cause) && (
                <small>
                  <strong>Historical Cause:</strong> {m.confirmed_cause || m.primary_suspected_cause}
                </small>
              )}
              {m.corrective_action_text && (
                <small>
                  <strong>Verified Repair Action:</strong> {m.corrective_action_text}
                </small>
              )}
              {m.recommended_first_check && (
                <small>
                  <strong>Recommended First Check:</strong> {m.recommended_first_check}
                </small>
              )}
            </article>
          ))}
        </div>
      )}

      <div className="review-actions">
        <button type="button" className="button-light" onClick={onBackToReview}>
          ← Back to Review
        </button>
        <button type="button" className="button-light" onClick={onSkipToResolution}>
          Skip to Resolution
        </button>
        <button type="button" className="button-primary" onClick={onStartTroubleshoot}>
          Start Guided Troubleshooting →
        </button>
      </div>
    </section>
  );
}
