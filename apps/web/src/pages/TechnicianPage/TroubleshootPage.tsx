import { useEffect, useState } from 'react';
import {
  listTroubleshootSteps,
  logTroubleshootStep,
  requestNextCheck,
  type GuidedSessionStep,
  type GuidedStepResult,
  type NextCheckProposal,
} from '../../api/search';
import { RISK_TIER_META } from '../../data/equipmentTaxonomy';
import { DIAGNOSIS_UNCONFIRMED_BANNER, isTier3Blocked } from '../../features/sprint3Guards';
import { Icon } from '../../component/technicainComponent/Icons';

const OFFLINE_FALLBACK_CHECK: NextCheckProposal = {
  safety_banner: DIAGNOSIS_UNCONFIRMED_BANNER,
  step_order: 1,
  tier: 1,
  requires_supervisor_approval: false,
  check_title: 'External visual, sound & temperature check',
  procedure:
    'While offline or unlinked, inspect exterior housing, seals, belt/coupling guard, and airflow without disassembly.',
  safety_warning: 'Follow site PPE and isolation requirements before inspection.',
  cited_case_ids: [],
  differentiates_between: [],
  can_proceed_to_resolution: true,
};

export function TroubleshootPage({
  caseId,
  online,
  equipmentLabel,
  initialProposal = null,
  initialSteps = [],
  onBackToMatches,
  onProceedToResolution,
}: {
  caseId: string | null;
  online: boolean;
  equipmentLabel: string;
  initialProposal?: NextCheckProposal | null;
  initialSteps?: GuidedSessionStep[];
  onBackToMatches: () => void;
  onProceedToResolution: (steps: GuidedSessionStep[]) => void;
}) {
  const [proposal, setProposal] = useState<NextCheckProposal | null>(
    initialProposal ?? (!caseId || !online ? OFFLINE_FALLBACK_CHECK : null),
  );
  const [steps, setSteps] = useState<GuidedSessionStep[]>(initialSteps);
  const [loading, setLoading] = useState(Boolean(caseId && online && !initialProposal));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<GuidedStepResult>('NORMAL');
  const [measurement, setMeasurement] = useState('');
  const [notes, setNotes] = useState('');

  useEffect(() => {
    if (initialProposal || !caseId || !online) return;
    const controller = new AbortController();
    let active = true;

    void Promise.all([
      listTroubleshootSteps(caseId, controller.signal),
      requestNextCheck(caseId, undefined, controller.signal),
    ])
      .then(([stepsRes, nextRes]) => {
        if (!active) return;
        setSteps(stepsRes.items);
        setProposal(nextRes);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Could not load next guided check.');
        setProposal((cur) => cur ?? OFFLINE_FALLBACK_CHECK);
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [caseId, online, initialProposal]);

  const tierBlocked = isTier3Blocked(proposal);
  const tierMeta = proposal ? RISK_TIER_META[proposal.tier] : RISK_TIER_META[1];

  const handleSubmitStep = async () => {
    if (!proposal || tierBlocked || submitting) return;
    setError(null);

    if (!caseId || !online) {
      const localStep: GuidedSessionStep = {
        session_step_id: crypto.randomUUID(),
        organization_id: 'offline',
        case_id: caseId ?? 'offline',
        step_order: steps.length + 1,
        tier: proposal.tier,
        recommended_check: proposal.check_title,
        procedure_text: proposal.procedure,
        cited_case_ids: proposal.cited_case_ids,
        differentiates_between: proposal.differentiates_between,
        requires_supervisor_approval: proposal.requires_supervisor_approval,
        supervisor_preapproved_by: null,
        technician_result: result,
        measurement_json: measurement.trim() ? { reading: measurement.trim() } : {},
        technician_notes: notes.trim() || null,
        performed_by: 'offline-technician',
        created_at: new Date().toISOString(),
      };
      setSteps((cur) => [...cur, localStep]);
      setMeasurement('');
      setNotes('');
      setProposal({
        ...OFFLINE_FALLBACK_CHECK,
        step_order: steps.length + 2,
        tier: 2,
        check_title: 'Operating temperature, vibration & load check',
        procedure: `Measure operating condition on ${equipmentLabel || 'asset'} using non-invasive handheld meters.`,
      });
      return;
    }

    setSubmitting(true);
    try {
      const saved = await logTroubleshootStep(caseId, {
        step_order: proposal.step_order,
        tier: proposal.tier,
        recommended_check: proposal.check_title,
        procedure_text: proposal.procedure,
        cited_case_ids: proposal.cited_case_ids,
        differentiates_between: proposal.differentiates_between,
        supervisor_preapproved_by: null,
        technician_result: result,
        measurement_json: measurement.trim() ? { reading: measurement.trim() } : {},
        technician_notes: notes.trim() || null,
      });
      setSteps((cur) => [...cur, saved.step]);
      setMeasurement('');
      setNotes('');
      const next = await requestNextCheck(caseId);
      setProposal(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not log check result.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="panel technician-flow-panel">
      <div className="section-heading">
        <div>
          <span className="eyebrow">STEP 5 OF 6 · GUIDED VERIFICATION GATE</span>
          <h2>Guided Troubleshooting</h2>
          <p>Falsify competing causes safely in Tier 1 → Tier 2 → Tier 3 order for {equipmentLabel || 'asset'}.</p>
        </div>
        <span className="review-badge">
          {steps.length} Step{steps.length === 1 ? '' : 's'} Logged
        </span>
      </div>

      <div className="safety-banner" role="alert">
        <Icon name="shield" />
        <span>
          <strong>{DIAGNOSIS_UNCONFIRMED_BANNER}</strong>
        </span>
      </div>

      {!caseId && (
        <div className="review-note" style={{ marginTop: 0, marginBottom: '14px' }}>
          <Icon name="info" />
          <span>Working in offline SOP mode — logged check notes stay in this session until submission.</span>
        </div>
      )}

      {loading ? (
        <p className="storage-hint">Loading recommended next check…</p>
      ) : proposal ? (
        <div className="check-card">
          <div className="match-card-head">
            <div>
              <span className={`tier-badge tier-${proposal.tier}`}>{tierMeta.label}</span>
              <h3 style={{ margin: '8px 0 2px', fontSize: '16px', color: 'var(--ink)' }}>
                Step {proposal.step_order}: {proposal.check_title}
              </h3>
            </div>
            <span className="meta-pill">{tierMeta.shortBadge}</span>
          </div>

          <div className="check-procedure">{proposal.procedure}</div>

          {proposal.safety_warning && (
            <div className="review-note" style={{ marginTop: 0 }}>
              <Icon name="alert" />
              <span><strong>Safety Note:</strong> {proposal.safety_warning}</span>
            </div>
          )}

          {proposal.differentiates_between.length > 0 && (
            <div className="pill-row">
              <strong style={{ fontSize: '11px', color: 'var(--muted)' }}>Differentiates between:</strong>
              {proposal.differentiates_between.map((cause) => (
                <span className="meta-pill" key={cause}>{cause}</span>
              ))}
            </div>
          )}

          <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
            <strong>Evidence:</strong>{' '}
            {proposal.cited_case_ids.length > 0
              ? proposal.cited_case_ids.join(', ')
              : 'General safe inspection protocol (no direct verified case match)'}
          </div>

          {tierBlocked && (
            <div className="safety-banner critical" role="alert" style={{ marginBottom: 0 }}>
              <Icon name="alert" />
              <span>
                <strong>Supervisor Approval + LOTO Required:</strong> This Tier 3 intrusive action cannot be executed or
                logged autonomously. Obtain supervisor sign-off and Lockout/Tagout before proceeding, or escalate in
                Resolution.
              </span>
            </div>
          )}

          <div className="field">
            <span>Check Result</span>
            <div className="result-toggle-group" role="group" aria-label="Check result">
              {(['NORMAL', 'ABNORMAL', 'UNABLE_TO_VERIFY'] as GuidedStepResult[]).map((val) => {
                const selectedClass =
                  result === val
                    ? val === 'NORMAL'
                      ? 'selected-normal'
                      : val === 'ABNORMAL'
                        ? 'selected-abnormal'
                        : 'selected-unable'
                    : '';
                const label = val === 'NORMAL' ? 'Normal' : val === 'ABNORMAL' ? 'Abnormal' : 'Unable to verify';
                return (
                  <button
                    key={val}
                    type="button"
                    disabled={tierBlocked}
                    className={`result-toggle ${selectedClass}`}
                    onClick={() => setResult(val)}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="field-row">
            <label className="field">
              <span>Measurement reading <small>(optional)</small></span>
              <input
                value={measurement}
                disabled={tierBlocked}
                placeholder="e.g. 94 °C, 4.2 mm/s, 7.1 bar"
                onChange={(e) => setMeasurement(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Check notes <small>(optional)</small></span>
              <input
                value={notes}
                disabled={tierBlocked}
                placeholder="Observed condition or gauge behavior…"
                onChange={(e) => setNotes(e.target.value)}
              />
            </label>
          </div>

          <button
            type="button"
            className="button-primary"
            disabled={tierBlocked || submitting}
            onClick={() => void handleSubmitStep()}
          >
            <Icon name="check" />
            {submitting
              ? 'Saving step…'
              : tierBlocked
                ? 'Supervisor Approval & LOTO Required'
                : 'Submit Step Result & Get Next Check'}
          </button>
        </div>
      ) : null}

      {error && <div className="field-error" role="alert">{error}</div>}

      {steps.length > 0 && (
        <div className="history-trail">
          <strong style={{ fontSize: '12px', color: 'var(--muted)', textTransform: 'uppercase' }}>
            Troubleshooting History
          </strong>
          {steps.map((s) => (
            <div className="history-step" key={s.session_step_id}>
              <div>
                <strong>Step {s.step_order}: {s.recommended_check}</strong>
                {s.technician_notes && <div style={{ color: 'var(--muted)', marginTop: '2px' }}>{s.technician_notes}</div>}
              </div>
              <span
                className={`status-tag ${
                  s.technician_result === 'NORMAL'
                    ? 'approved'
                    : s.technician_result === 'ABNORMAL'
                      ? 'rejected'
                      : 'pending'
                }`}
              >
                {s.technician_result}
              </span>
            </div>
          ))}
        </div>
      )}

      <div className="review-actions">
        <button type="button" className="button-light" onClick={onBackToMatches}>
          ← Back to Similar Cases
        </button>
        <button type="button" className="button-primary" onClick={() => onProceedToResolution(steps)}>
          Record Cause &amp; Resolution →
        </button>
      </div>
    </section>
  );
}
