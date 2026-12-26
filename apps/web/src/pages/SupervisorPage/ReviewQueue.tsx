import { useState } from 'react'
import { Link } from 'react-router'
import EmptyState from '../../component/supervisorComponent/EmptyState'
import { Icon } from '../../component/supervisorComponent/Icons'
import PageIntro from '../../component/supervisorComponent/PageIntro'
import Panel from '../../component/supervisorComponent/Panel'
import StatusTag from '../../component/supervisorComponent/StatusTag'
import { useCases } from '../../content/CasesContext'
import {
  EQUIPMENT_TAXONOMY,
  getSubsystemsForClass,
  normalizeSubsystem,
  resolveEquipmentClass,
} from '../../data/equipmentTaxonomy'
import type { Status } from '../../types'

type StatusFilter = 'All' | Status

export default function ReviewQueue() {
  const { cases } = useCases()
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('All')
  const [equipmentClassId, setEquipmentClassId] = useState('')
  const [subsystemFilter, setSubsystemFilter] = useState('')

  const canonicalSubsystems = getSubsystemsForClass(equipmentClassId)

  const hasActiveFilter = Boolean(search.trim() || statusFilter !== 'All' || equipmentClassId || subsystemFilter)

  const shown = cases.filter((c) => {
    if (statusFilter !== 'All' && c.status !== statusFilter) return false
    if (equipmentClassId) {
      const cls = resolveEquipmentClass(c.equipment)
      if (!cls || cls.id !== equipmentClassId) return false
    }
    if (subsystemFilter) {
      const norm = normalizeSubsystem(equipmentClassId || c.equipment, c.subsystem)
      if (!norm || norm.name.toLowerCase() !== subsystemFilter.toLowerCase()) return false
    }
    const q = search.trim().toLowerCase()
    if (!q) return true
    return [c.id, c.equipment, c.subsystem ?? '', c.issue, c.byName ?? '', c.by].join(' ').toLowerCase().includes(q)
  })

  return (
    <>
      <PageIntro title="Supervisor review queue" description="Filter technician submissions by equipment class, subsystem, and status." />
      <div className="queue-stack">
        <Panel
          eyebrow="FILTERS"
          title="Queue Filters"
          className="queue-filter-panel"
          badge={
            hasActiveFilter ? (
              <button
                type="button"
                className="button-light"
                style={{ minHeight: '32px', padding: '4px 11px' }}
                onClick={() => {
                  setSearch('')
                  setStatusFilter('All')
                  setEquipmentClassId('')
                  setSubsystemFilter('')
                }}
              >
                Clear filters
              </button>
            ) : undefined
          }
        >
          <div className="queue-filter-bar" role="region" aria-label="Queue filters">
            <label className="field">
              <span>Search</span>
              <div className="input-icon">
                <Icon name="search" />
                <input placeholder="Search ID, symptom, technician, or equipment…" value={search} onChange={(e) => setSearch(e.target.value)} />
              </div>
            </label>

            <div className="field">
              <span>Status</span>
              <div className="filter-tabs">
                {(['All', 'Pending', 'Approved', 'Rejected'] as StatusFilter[]).map((st) => (
                  <button
                    key={st}
                    type="button"
                    className={statusFilter === st ? 'active' : ''}
                    onClick={() => setStatusFilter(st)}
                  >
                    {st}
                  </button>
                ))}
              </div>
            </div>

            <label className="field">
              <span>Equipment class</span>
              <select
                value={equipmentClassId}
                onChange={(e) => {
                  setEquipmentClassId(e.target.value)
                  setSubsystemFilter('')
                }}
              >
                <option value="">All classes</option>
                {EQUIPMENT_TAXONOMY.map((cls) => (
                  <option key={cls.id} value={cls.id}>{cls.name} ({cls.id})</option>
                ))}
              </select>
            </label>

            <label className="field">
              <span>Canonical subsystem</span>
              <select
                value={subsystemFilter}
                disabled={!equipmentClassId}
                onChange={(e) => setSubsystemFilter(e.target.value)}
              >
                <option value="">{equipmentClassId ? 'All subsystems' : 'Select class first'}</option>
                {canonicalSubsystems.map((sub) => (
                  <option key={sub.code} value={sub.name}>{sub.code} · {sub.name}</option>
                ))}
              </select>
            </label>
          </div>
        </Panel>

        <Panel
          eyebrow="SUBMISSIONS"
          title={`Review queue (${shown.length})`}
          subtitle="Open a submission to review audio, transcript, and checklist gates."
        >
          {shown.length ? (
            <>
              <div className="queue-head">
                <span>Case ID</span><span>Equipment</span><span>Issue</span><span>Submitted By</span><span>Action</span>
              </div>
              <div className="queue-list">
                {shown.map((c) => (
                  <div key={c.id} className="queue-row">
                    <b className="q-id">{c.id.slice(0, 8)}</b>
                    <StatusTag status={c.status} className="q-status" />
                    <span className="q-equipment">
                      {c.equipment}
                      {c.subsystem ? ` · ${c.subsystem}` : ''}
                    </span>
                    <span className="q-issue">{c.issue}</span>
                    <span className="q-by" data-label="Submitted by" title={c.by}>
                      {c.byName ? (
                        <>
                          <strong style={{ color: 'var(--ink)' }}>{c.byName}</strong>
                          <small style={{ display: 'block', color: 'var(--muted)', fontSize: '11px' }}>{c.by.slice(0, 8)}</small>
                        </>
                      ) : (
                        c.by || '—'
                      )}
                    </span>
                    <div className={c.status === 'Pending' ? 'q-action' : 'q-action status-only'}>
                      {c.status === 'Pending' ? (
                        <Link to={`/supervisor/decide/${c.id}`} className="button-primary">Inspect</Link>
                      ) : (
                        <Link to={`/supervisor/decide/${c.id}`} style={{ textDecoration: 'none' }}>
                          <StatusTag status={c.status} />
                        </Link>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <EmptyState
              title={cases.length ? 'No matching cases' : 'No cases yet'}
              text={cases.length ? 'Clear or adjust the filters to inspect other submissions.' : 'New cases submitted by technicians will appear here.'}
            />
          )}
        </Panel>
      </div>
    </>
  )
}
