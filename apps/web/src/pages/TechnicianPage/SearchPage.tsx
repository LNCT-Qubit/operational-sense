import { useState } from 'react';
import { DraftApiError } from '../../api/drafts';
import { getAccessToken } from '../../api/session';
import {
  resolveServerSubsystemId,
  searchHybridCases,
  type SearchMatchItem,
  type SearchMode,
  type SearchSimilarResponse,
} from '../../api/search';
import {
  EQUIPMENT_TAXONOMY,
  getSubsystemsForClass,
  normalizeSubsystem,
} from '../../data/equipmentTaxonomy';
import { Icon } from '../../component/technicainComponent/Icons';
import { evidenceBadgeClass } from '../../features/sprint3Guards';
import { Field, PageIntro, StorageAlertBanner } from './shared';

export function SearchPage({
  online,
  title = 'Hybrid case search',
  description = 'Search verified operational cases using Stage 1 ISO 14224 filtering and pgvector similarity.',
  eyebrow = 'VERIFIED CASE LIBRARY',
}: {
  online: boolean;
  title?: string;
  description?: string;
  eyebrow?: string;
}) {
  const [query, setQuery] = useState('');
  const [equipmentClassId, setEquipmentClassId] = useState('');
  const [subsystem, setSubsystem] = useState('');
  const [mode, setMode] = useState<SearchMode>('hybrid');
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<SearchSimilarResponse | null>(null);

  const canonicalSubsystems = getSubsystemsForClass(equipmentClassId);
  const matches: SearchMatchItem[] = response?.matches ?? [];

  const runSearch = async () => {
    const trimmed = query.trim();
    if (!trimmed) return;
    if (!online || !getAccessToken()) {
      setError('Connect to the network and sign in to search verified cases.');
      setSearched(true);
      return;
    }
    setSearching(true);
    setError(null);
    setResponse(null);
    setSearched(true);
    try {
      const numericSubId = await resolveServerSubsystemId(equipmentClassId || undefined, subsystem || undefined);
      const res = await searchHybridCases({
        q: trimmed,
        equipment_class_id: equipmentClassId || null,
        subsystem_id: numericSubId,
        mode,
        limit: 15,
      });
      setResponse(res);
    } catch (err) {
      if (err instanceof DraftApiError && err.code === 'UNEXPECTED_RESPONSE') {
        setError('Unexpected response');
      } else {
        setError('Unable to retrieve cases');
      }
    } finally {
      setSearching(false);
    }
  };

  return (
    <>
      <PageIntro title={title} description={description} />

      <div className="safety-banner" role="note">
        <Icon name="alert" />
        <span>
          <strong>Similarity ≠ Diagnosis.</strong> Retrieved cases reflect verified historical incidents matching on
          selected signals; always run physical Tier 1 → Tier 2 checks before taking intrusive action.
        </span>
      </div>

      <div className="search-layout">
        <section className="panel search-form">
          <div className="section-heading" style={{ marginBottom: '12px' }}>
            <div>
              <span className="eyebrow">{eyebrow}</span>
              <h2>Stage 1 &amp; Query Filters</h2>
            </div>
          </div>

          <Field
            label="Symptom / colloquial query (required)"
            value={query}
            onChange={setQuery}
            placeholder="e.g. compressor discharge temperature high cooling fins dusty"
            multiline
          />

          <label className="field" style={{ marginBottom: '13px' }}>
            <span>Equipment class</span>
            <select
              value={equipmentClassId}
              onChange={(e) => {
                setEquipmentClassId(e.target.value);
                setSubsystem('');
              }}
            >
              <option value="">All equipment classes</option>
              {EQUIPMENT_TAXONOMY.map((c) => (
                <option key={c.id} value={c.id}>{c.name} ({c.id})</option>
              ))}
            </select>
          </label>

          <label className="field" style={{ marginBottom: '13px' }}>
            <span>Canonical subsystem</span>
            <select
              value={subsystem}
              disabled={!equipmentClassId}
              onChange={(e) => setSubsystem(e.target.value)}
            >
              <option value="">{equipmentClassId ? 'All subsystems' : 'Select equipment class first'}</option>
              {canonicalSubsystems.map((s) => (
                <option key={s.code} value={s.name}>{s.code} · {s.name}</option>
              ))}
            </select>
          </label>

          <div className="field">
            <span>Retrieval mode</span>
            <div className="mode-switch" role="group" aria-label="Search mode">
              <button
                type="button"
                className={mode === 'hybrid' ? 'selected' : ''}
                onClick={() => setMode('hybrid')}
              >
                Hybrid (ISO + pgvector)
              </button>
              <button
                type="button"
                className={mode === 'keyword_baseline' ? 'selected' : ''}
                onClick={() => setMode('keyword_baseline')}
              >
                Keyword Baseline
              </button>
            </div>
          </div>

          <div className="search-actions">
            <button
              type="button"
              className="button-primary"
              disabled={!query.trim() || searching}
              onClick={() => void runSearch()}
            >
              <Icon name="search" /> {searching ? 'Searching…' : 'Search Verified Cases'}
            </button>
            <button
              type="button"
              className="button-light"
              onClick={() => {
                setQuery('');
                setEquipmentClassId('');
                setSubsystem('');
                setSearched(false);
                setError(null);
                setResponse(null);
              }}
            >
              <Icon name="refresh" /> Clear
            </button>
          </div>
        </section>

        <section className="panel results-panel">
          <div className="results-heading">
            <h2>Verified matches</h2>
            <div className="pill-row">
              {response && (
                <span className="meta-pill">
                  Mode: {response.mode_used === 'hybrid' ? 'Hybrid' : 'Keyword Baseline'}
                  {response.fallback_used ? ' (FTS fallback)' : ''}
                </span>
              )}
              {response?.collision_detected && (
                <span className="evidence-pill limited">Symptom Collision Detected</span>
              )}
              <span>{searched ? `${matches.length} match(es)` : 'Verified only'}</span>
            </div>
          </div>

          {error && <StorageAlertBanner message={error} onDismiss={() => setError(null)} />}

          {!searched ? (
            <div className="empty-state">
              <span className="empty-icon"><Icon name="search" /></span>
              <h3>Search verified cases</h3>
              <p>Filter by equipment class and canonical subsystem to search quarantined-free verified historical cases.</p>
            </div>
          ) : searching ? (
            <p className="storage-hint" role="status">Searching historical cases...</p>
          ) : error ? null : response && (response.no_evidence || matches.length === 0) ? (
            <div className="empty-state compact">
              <span className="empty-icon"><Icon name="database" /></span>
              <h3>No matching result found</h3>
              {(response.no_evidence || response.evidence_strength === 'No evidence') && (
                <span className="evidence-pill none" style={{ marginBottom: '6px' }}>
                  Evidence unavailable
                </span>
              )}
              <p>
                {response.no_evidence
                  ? `Evidence unavailable for "${query}" under the selected Stage 1 filters.`
                  : `No matching result found for "${query}" under the selected Stage 1 filters.`}
              </p>
            </div>
          ) : !response ? null : (
            <div style={{ display: 'grid', gap: '12px', marginTop: '14px' }}>
              {matches.map((m) => {
                const normSub = normalizeSubsystem(m.equipment_class_id, m.subsystem_name ?? undefined);
                return (
                  <article className="match-card" key={m.case_id}>
                    <div className="match-card-head">
                      <div>
                        <strong>
                          #{m.match_rank} · {m.case_reference}
                          {m.model_designation ? ` · ${m.model_designation}` : ''}
                        </strong>
                        <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                          {m.case_title || m.confirmed_cause || m.primary_suspected_cause || m.equipment_class_id}
                        </div>
                      </div>
                      <div className="pill-row">
                        <span className={evidenceBadgeClass(m.evidence_strength)}>
                          {m.evidence_strength === 'No evidence' ? 'Evidence unavailable' : m.evidence_strength}
                        </span>
                        <span className="meta-pill">
                          {m.confirmed_count} Confirmed / {m.rejected_count} Rejected
                        </span>
                        {m.is_synthetic && <span className="meta-pill">Synthetic Demo</span>}
                      </div>
                    </div>

                    <div className="pill-row">
                      <span className="meta-pill">{m.equipment_class_id}</span>
                      {m.model_designation && (
                        <span className="meta-pill">Model: {m.model_designation}</span>
                      )}
                      {(normSub || m.subsystem_name) && (
                        <span className="meta-pill">
                          {normSub ? `${normSub.code} · ${normSub.name}` : m.subsystem_name}
                        </span>
                      )}
                      {m.observed_outcome && <span className="meta-pill">{m.observed_outcome}</span>}
                    </div>

                    <p>{m.symptom_text}</p>
                    {(m.confirmed_cause || m.primary_suspected_cause) && (
                      <small><strong>Cause:</strong> {m.confirmed_cause || m.primary_suspected_cause}</small>
                    )}
                    {m.corrective_action_text && (
                      <small><strong>Action:</strong> {m.corrective_action_text}</small>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
