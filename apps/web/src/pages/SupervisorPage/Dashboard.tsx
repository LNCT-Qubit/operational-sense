import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { getAccessToken } from '../../api/session'
import { getSupervisorDashboard, type SupervisorDashboardSummary } from '../../api/search'
import EmptyState from '../../component/supervisorComponent/EmptyState'
import { Icon, type IconName } from '../../component/supervisorComponent/Icons'
import PageIntro from '../../component/supervisorComponent/PageIntro'
import Panel from '../../component/supervisorComponent/Panel'
import StatusTag from '../../component/supervisorComponent/StatusTag'
import { useCases } from '../../content/CasesContext'

export default function Dashboard() {
  const { cases } = useCases()
  const [summary, setSummary] = useState<SupervisorDashboardSummary | null>(null)

  useEffect(() => {
    if (!navigator.onLine || !getAccessToken()) return
    const controller = new AbortController()
    void getSupervisorDashboard(controller.signal)
      .then((res) => setSummary(res))
      .catch(() => {
        // Fallback gracefully to CasesContext metrics
      })
    return () => controller.abort()
  }, [cases.length])

  const localPending = cases.filter((c) => c.status === 'Pending')
  const countStatus = (s: string) => cases.filter((c) => c.status === s).length

  const kpis = summary?.kpis ?? {
    pending_review: localPending.length,
    approved_cases: countStatus('Approved'),
    rejected_drafts: countStatus('Rejected'),
    verified_this_shift: countStatus('Approved'),
  }

  const stats: { label: string; n: number; icon: IconName }[] = [
    { label: 'Pending Review', n: kpis.pending_review, icon: 'clock' },
    { label: 'Approved Cases', n: kpis.approved_cases, icon: 'check' },
    { label: 'Rejected Drafts', n: kpis.rejected_drafts, icon: 'close' },
    { label: 'Verified This Shift', n: kpis.verified_this_shift, icon: 'shield' },
  ]

  const urgentRows = summary?.urgent_pending ?? localPending.slice(0, 5).map((c) => ({
    draft_id: c.id,
    equipment: c.equipment,
    symptom: c.issue,
    capture_mode: c.mode ?? 'text',
    created_by: c.by,
    created_at: c.createdAt ?? '',
  }))

  const activityRows = summary?.recent_activity ?? []

  return (
    <>
      <PageIntro
        title="Supervisor dashboard"
        description="Monitor verification KPIs, urgent pending submissions, and shift audit activity."
      />

      <div className="split-layout">
        <Panel eyebrow="SHIFT KPIs" title="Verification Overview" subtitle="Live queue and verified knowledge metrics.">
          <div className="stat-grid">
            {stats.map(({ label, n, icon }) => (
              <div key={label} className="stat-card">
                <span className="draft-icon"><Icon name={icon} /></span>
                <div>
                  <b>{n}</b>
                  <span>{label}</span>
                </div>
              </div>
            ))}
          </div>

          <div style={{ marginTop: '20px' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '10px' }}>
              <strong style={{ fontSize: '13px', color: 'var(--ink)' }}>Urgent Pending Reviews</strong>
              <Link to="/supervisor/queue" style={{ fontSize: '12px', color: 'var(--accent)', fontWeight: 700 }}>
                View all →
              </Link>
            </div>
            {urgentRows.length > 0 ? (
              <div className="draft-list">
                {urgentRows.map((u) => (
                  <div key={u.draft_id} className="draft-item">
                    <span className="draft-icon"><Icon name={u.capture_mode === 'voice' ? 'mic' : 'file'} /></span>
                    <div className="draft-copy">
                      <strong>{u.draft_id.slice(0, 8)} · {u.equipment || 'Field Capture'}</strong>
                      <p>{u.symptom || 'Pending observation review'}</p>
                      <small>{u.capture_mode.toUpperCase()} · {u.created_at ? new Date(u.created_at).toLocaleString() : 'Recent'}</small>
                    </div>
                    <Link
                      to={`/supervisor/decide/${u.draft_id}`}
                      className="button-primary"
                      style={{ minHeight: '32px', padding: '6px 11px' }}
                    >
                      Inspect →
                    </Link>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyState title="Queue clear" text="No pending technician submissions require immediate sign-off." />
            )}
          </div>

          <div className="panel-actions">
            <Link to="/supervisor/queue" className="button-light"><Icon name="list" /> Open Review Queue</Link>
            <Link to="/supervisor/archive" className="button-primary"><Icon name="search" /> Search Verified Archive</Link>
          </div>
        </Panel>

        <Panel eyebrow="AUDIT TRAIL" title="Recent Activity" subtitle="Chronological verification and case workflow log.">
          {activityRows.length > 0 ? (
            <div className="draft-list">
              {activityRows.map((act) => (
                <div key={act.audit_id} className="draft-item">
                  <span className="draft-icon"><Icon name="shield" /></span>
                  <div className="draft-copy">
                    <strong>{act.action}</strong>
                    <p>{act.entity_type}{act.entity_id ? ` · ${act.entity_id.slice(0, 8)}` : ''}</p>
                    <small>{new Date(act.created_at).toLocaleString()}</small>
                  </div>
                </div>
              ))}
            </div>
          ) : cases.length > 0 ? (
            <div className="draft-list">
              {[...cases].slice(0, 6).map((c) => (
                <Link key={c.id} to={`/supervisor/decide/${c.id}`} className="draft-item">
                  <span className="draft-icon"><Icon name="file" /></span>
                  <div className="draft-copy">
                    <strong>{c.id.slice(0, 8)} · {c.equipment}</strong>
                    <p>{c.issue}</p>
                    <small>Submitted by {c.by || '—'}</small>
                  </div>
                  <StatusTag status={c.status} />
                </Link>
              ))}
            </div>
          ) : (
            <EmptyState title="No recent activity" text="Verification actions and technician submissions will appear here." />
          )}
        </Panel>
      </div>
    </>
  )
}
