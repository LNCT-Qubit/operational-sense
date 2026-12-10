import { useState } from 'react';
import { getAccessToken } from '../../api/session';
import {
  listServerDrafts,
  searchServerCases,
  type ServerCaseItem,
  type ServerDraftDetail,
} from '../../api/drafts';
import { Icon } from '../../component/technicainComponent/Icons';
import { Field, PageIntro, StorageAlertBanner } from './shared';

export function SearchPage({ online }: { online: boolean }) {
  const [query, setQuery] = useState('');
  const [equipment, setEquipment] = useState('');
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [caseResults, setCaseResults] = useState<ServerCaseItem[]>([]);
  const [draftResults, setDraftResults] = useState<ServerDraftDetail[]>([]);

  const runSearch = async () => {
    const trimmed = query.trim();
    if (!trimmed) return;
    if (!online || !getAccessToken()) {
      setError('Connect to the network and sign in to search server cases and notes.');
      setSearched(true);
      return;
    }
    setSearching(true);
    setError(null);
    setSearched(true);
    try {
      const [casesRes, draftsRes] = await Promise.all([
        searchServerCases({ q: trimmed, equipment_class_id: equipment.trim() || undefined, limit: 20 }),
        listServerDrafts({ q: trimmed, limit: 20 }),
      ]);
      setCaseResults(casesRes.items);
      setDraftResults(draftsRes.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Search failed.');
    } finally {
      setSearching(false);
    }
  };

  return (
    <>
      <PageIntro
        title="Technician search cases"
        description="Search live operational cases and synced field notes to support troubleshooting."
      />
      <div className="search-layout">
        <section className="panel search-form">
          <h2>Search cases</h2>
          <Field
            label="Symptom / issue (required)"
            value={query}
            onChange={setQuery}
            placeholder="Describe the symptom or issue…"
            multiline
          />
          <Field
            label="Equipment class filter (optional)"
            value={equipment}
            onChange={setEquipment}
            placeholder="e.g. EQ-PUMP"
          />
          <div className="search-actions">
            <button type="button" className="button-primary" disabled={!query.trim() || searching} onClick={() => void runSearch()}>
              <Icon name="search" /> {searching ? 'Searching…' : 'Search'}
            </button>
            <button
              type="button"
              className="button-light"
              onClick={() => {
                setQuery('');
                setEquipment('');
                setSearched(false);
                setError(null);
                setCaseResults([]);
                setDraftResults([]);
              }}
            >
              <Icon name="refresh" /> Clear
            </button>
          </div>
          <div className="review-note">
            <Icon name="info" /> Similarity is not a diagnosis.
          </div>
        </section>

        <section className="panel results-panel">
          <div className="results-heading">
            <h2>Search results</h2>
            <span>{searched ? `${caseResults.length + draftResults.length} match(es)` : 'Case library'}</span>
          </div>
          {error && <StorageAlertBanner message={error} onDismiss={() => setError(null)} />}
          {!searched ? (
            <div className="empty-state">
              <span className="empty-icon"><Icon name="search" /></span>
              <h3>Search for cases</h3>
              <p>Enter a symptom or keyword and click Search to query live server cases and synced notes.</p>
            </div>
          ) : searching ? (
            <p className="storage-hint">Searching server records…</p>
          ) : caseResults.length === 0 && draftResults.length === 0 ? (
            <div className="empty-state compact">
              <span className="empty-icon"><Icon name="database" /></span>
              <h3>No matching records</h3>
              <p>No operational cases or synced drafts matched "{query}".</p>
            </div>
          ) : (
            <div className="draft-list">
              {caseResults.map((c) => (
                <article className="draft-item" key={c.case_id}>
                  <span className="draft-icon"><Icon name="database" /></span>
                  <div className="draft-copy">
                    <strong>{c.case_reference} · {c.case_title || c.equipment_class_id}</strong>
                    <p>{c.symptom_text}</p>
                    <small>
                      Status: {c.case_status}
                      {c.primary_suspected_cause ? ` · Cause: ${c.primary_suspected_cause}` : ''}
                    </small>
                  </div>
                </article>
              ))}
              {draftResults.map((d) => (
                <article className="draft-item" key={d.id}>
                  <span className="draft-icon"><Icon name={d.capture_mode === 'voice' ? 'mic' : 'file'} /></span>
                  <div className="draft-copy">
                    <strong>{d.equipment || 'Synced field note'}</strong>
                    <p>{d.observation || d.symptom || '(No text)'}</p>
                    <small>Note · {d.status} · {new Date(d.created_at).toLocaleString()}</small>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
