import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter, Route, Routes } from 'react-router';
import { describe, expect, it } from 'vitest';
import { CasesProvider } from '../../content/CasesContext';
import {
  EQUIPMENT_TAXONOMY,
  getSubsystemsForClass,
  normalizeSubsystem,
  RISK_TIER_META,
} from '../../data/equipmentTaxonomy';
import ApproveReject from '../../pages/SupervisorPage/ApproveReject';
import { MatchesPage } from '../../pages/TechnicianPage/MatchesPage';
import { TroubleshootPage } from '../../pages/TechnicianPage/TroubleshootPage';
import {
  canRejectWithComment,
  DIAGNOSIS_UNCONFIRMED_BANNER,
  isChecklistComplete,
  isTier3Blocked,
  SIMILARITY_BANNER_TEXT,
  validateResolutionForm,
} from '../sprint3Guards';

describe('ISO 14224 Equipment Taxonomy (Sprint 3)', () => {
  it('defines 3 equipment classes and 15 canonical subsystems (5 per class)', () => {
    expect(EQUIPMENT_TAXONOMY).toHaveLength(3);
    const totalSubsystems = EQUIPMENT_TAXONOMY.reduce((sum, cls) => sum + cls.canonicalSubsystems.length, 0);
    expect(totalSubsystems).toBe(15);
    expect(getSubsystemsForClass('EQ-PUMP')).toHaveLength(5);
    expect(getSubsystemsForClass('EQ-MOTOR')).toHaveLength(5);
    expect(getSubsystemsForClass('EQ-COMP')).toHaveLength(5);
  });

  it('normalizes legacy v1 subsystem strings to canonical codes', () => {
    expect(normalizeSubsystem('EQ-PUMP', 'Impeller and casing')?.code).toBe('SUB-PUMP-03');
    expect(normalizeSubsystem(undefined, 'Oil System')?.code).toBe('SUB-COMP-02');
    expect(normalizeSubsystem('EQ-MOTOR', 'Terminal Box')?.code).toBe('SUB-MOT-05');
    expect(normalizeSubsystem('Centrifugal Pump', 'Suction Line')?.code).toBe('SUB-PUMP-05');
    expect(normalizeSubsystem('Three-Phase Induction Motor', 'Coupling')?.code).toBe('SUB-MOT-04');
  });

  it('marks Tier 3 checks as requiring supervisor approval in RISK_TIER_META', () => {
    expect(RISK_TIER_META[1].requiresApproval).toBe(false);
    expect(RISK_TIER_META[2].requiresApproval).toBe(false);
    expect(RISK_TIER_META[3].requiresApproval).toBe(true);
  });
});

describe('Technician Pages T4, T5, T6 Safety Guardrails', () => {
  it('renders Similarity != Diagnosis banner, Evidence Strength, and zero diagnostic probability % on T4', () => {
    const html = renderToStaticMarkup(
      <MatchesPage
        equipmentClassId="EQ-PUMP"
        subsystem="Bearing Assembly"
        symptom="Bearing housing overheating and grinding noise"
        online
        loading={false}
        error={null}
        response={{
          disclaimer: SIMILARITY_BANNER_TEXT,
          no_evidence: false,
          evidence_strength: 'Strong',
          collision_detected: true,
          stage1_filter_applied: {
            equipment_class_id: 'EQ-PUMP',
            subsystem_id: 1,
            relaxed: false,
          },
          mode_used: 'hybrid',
          fallback_used: false,
          matches: [
            {
              case_id: '11111111-1111-4111-8111-111111111111',
              case_reference: 'CASE-PUMP-001',
              case_title: 'Dry drive-end rolling bearing',
              equipment_class_id: 'EQ-PUMP',
              subsystem_id: 1,
              subsystem_name: 'Bearing Assembly',
              model_designation: 'Kirloskar DB-100',
              component_name: 'Rolling Element Bearing',
              symptom_text: 'High bearing temperature and metallic hum',
              operating_status: 'Continuous load',
              primary_suspected_cause: 'Grease starvation',
              confirmed_cause: 'Grease starvation',
              corrective_action_text: 'Regrease bearing and inspect lip seal',
              required_spares_text: 'Bearing 6309-2Z',
              observed_outcome: 'RESOLVED',
              confirmed_count: 29,
              rejected_count: 2,
              collision_cluster_id: 'CL-PUMP-VIB',
              source_reliability: 'A',
              is_synthetic: true,
              updated_at: '2026-12-10T00:00:00Z',
              evidence_strength: 'Strong',
              match_rank: 1,
              stage1_match: 'strict',
            },
          ],
        }}
        onRetrySearch={() => {}}
        onBackToReview={() => {}}
        onSkipToResolution={() => {}}
        onStartTroubleshoot={() => {}}
      />,
    );

    expect(html).toContain('Similarity ≠ Diagnosis');
    expect(html).toContain('Strong Evidence');
    expect(html).toContain('29 Confirmed / 2 Rejected');
    expect(html).toContain('Model: Kirloskar DB-100');
    expect(html).toContain('Symptom Collision Detected');
    expect(html).toContain('Synthetic Demo');
    expect(html).not.toMatch(/\d+\s*%/);
  });

  it('renders explicit no-evidence message when no verified matches exist', () => {
    const html = renderToStaticMarkup(
      <MatchesPage
        equipmentClassId="EQ-COMP"
        subsystem="Condensate Management"
        symptom="Unusual harmonic buzz"
        online
        loading={false}
        error={null}
        response={{
          disclaimer: SIMILARITY_BANNER_TEXT,
          no_evidence: true,
          evidence_strength: 'No evidence',
          collision_detected: false,
          stage1_filter_applied: { equipment_class_id: 'EQ-COMP', subsystem_id: null, relaxed: false },
          mode_used: 'hybrid',
          fallback_used: false,
          matches: [],
        }}
        onRetrySearch={() => {}}
        onBackToReview={() => {}}
        onSkipToResolution={() => {}}
        onStartTroubleshoot={() => {}}
      />,
    );

    expect(html).toContain('No verified historical evidence found');
  });

  it('enforces one check at a time and blocks autonomous Tier 3 execution on T5', () => {
    expect(isTier3Blocked({ tier: 1, requires_supervisor_approval: false })).toBe(false);
    expect(isTier3Blocked({ tier: 3, requires_supervisor_approval: true })).toBe(true);

    const html = renderToStaticMarkup(
      <TroubleshootPage
        caseId={null}
        online={false}
        equipmentLabel="Centrifugal Pump"
        initialProposal={{
          safety_banner: DIAGNOSIS_UNCONFIRMED_BANNER,
          step_order: 3,
          tier: 3,
          requires_supervisor_approval: true,
          check_title: 'Open pump casing to inspect impeller vanes',
          procedure: 'Isolate motor, perform LOTO, drain casing, and inspect vane erosion.',
          safety_warning: 'Hazardous stored energy — verify zero pressure.',
          cited_case_ids: ['CASE-PUMP-003'],
          differentiates_between: ['Cavitation erosion', 'Suction air ingress'],
          can_proceed_to_resolution: true,
        }}
        onBackToMatches={() => {}}
        onProceedToResolution={() => {}}
      />,
    );

    expect(html).toContain('Diagnosis is not confirmed — perform one check at a time');
    expect(html).toContain('Supervisor Approval + LOTO Required');
    expect(html).toContain('CASE-PUMP-003');
    expect(html).toContain('disabled=""');
  });

  it('validates root cause and repair action length on T6 Resolve', () => {
    expect(validateResolutionForm('bad', 'fixed pump')).not.toBeNull();
    expect(validateResolutionForm('Clogged cooler fins', 'bad')).not.toBeNull();
    expect(validateResolutionForm('Clogged cooler fins', 'Cleaned fins and restored airflow')).toBeNull();
  });
});

describe('Supervisor Anti-Rubber-Stamp Gate (ApproveReject)', () => {
  it('requires all 3 verification checklist items and >= 10 char rejection comments', () => {
    expect(
      isChecklistComplete({
        audio_transcript_reviewed: true,
        outcome_validated: true,
        safety_tier_checked: false,
      }),
    ).toBe(false);

    expect(
      isChecklistComplete({
        audio_transcript_reviewed: true,
        outcome_validated: true,
        safety_tier_checked: true,
      }),
    ).toBe(true);

    expect(canRejectWithComment('too short')).toBe(false);
    expect(canRejectWithComment('Incomplete vibration check notes.')).toBe(true);
  });

  it('renders Approve & Publish disabled until all 3 checklist gates are ticked', () => {
    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/supervisor/decide']}>
        <CasesProvider>
          <Routes>
            <Route path="/supervisor/decide/:id?" element={<ApproveReject />} />
          </Routes>
        </CasesProvider>
      </MemoryRouter>,
    );

    expect(html).toContain('3-Point Verification Checklist (Anti-Rubber-Stamp Gate)');
    expect(html).toContain('0/3 verified');
    expect(html).toMatch(/disabled[^>]*>.*Approve &amp; Publish/);
  });
});
