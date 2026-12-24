
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import { DraftApiError } from '../../api/drafts'
import {
  getReviewQueue,
  getVerifiedCases,
  type ReviewQueueItem,
  type ReviewStatus,
  type VerifiedCaseItem,
} from '../../api/review'
import EmptyState from '../../component/supervisorComponent/EmptyState'
import { Icon } from '../../component/supervisorComponent/Icons'
import PageIntro from '../../component/supervisorComponent/PageIntro'
import Panel from '../../component/supervisorComponent/Panel'

const statusLabel: Record<ReviewStatus, string> = {
  DRAFT: 'Draft',
  SUBMITTED: 'Submitted',
  UNDER_REVIEW: 'Awaiting second review',
  VERIFIED: 'Verified',
  REJECTED: 'Rejected',
  REVOKED: 'Revoked',
}

function getApiErrorMessage(error: unknown, fallback: string) {
  if (error instanceof DraftApiError) {
    switch (error.status) {
      case 401:
        return 'Your session has expired. Sign in again to continue.'
      case 403:
        return 'Your account is not authorized to access this resource.'
      case 404:
        return 'The requested resource is no longer available.'
      default:
        return error.message || fallback
    }
  }

  return error instanceof Error ? error.message : fallback
}

export default function ReviewQueue() {
  const [items, setItems] = useState<ReviewQueueItem[]>([])
  const [total, setTotal] = useState(0)

  const [verifiedItems, setVerifiedItems] = useState<VerifiedCaseItem[]>([])
  const [verifiedError, setVerifiedError] = useState('')

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<
    'ALL' | 'SUBMITTED' | 'UNDER_REVIEW'
  >('ALL')

  const loadQueue = useCallback(async (signal?: AbortSignal) => {
    setLoading(true)
    setError('')
    setVerifiedError('')

    try {
      const [queueResult, verifiedResult] = await Promise.allSettled([
        getReviewQueue({ limit: 100, offset: 0 }, signal),
        getVerifiedCases(signal),
      ])

      if (signal?.aborted) return

      // Handle review queue independently.
      if (queueResult.status === 'fulfilled') {
        setItems(queueResult.value.items)
        setTotal(queueResult.value.total)
      } else {
        setItems([])
        setTotal(0)

        setError(
          getApiErrorMessage(
            queueResult.reason,
            'Could not load the supervisor review queue.'
          )
        )
      }

      // Handle verified cases independently.
      if (verifiedResult.status === 'fulfilled') {
        setVerifiedItems(verifiedResult.value.items)
        setVerifiedError('')
      } else {
        setVerifiedItems([])

        setVerifiedError(
          getApiErrorMessage(
            verifiedResult.reason,
            'Could not load verified cases.'
          )
        )
      }
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return

      setError(
        getApiErrorMessage(
          err,
          'Could not load the supervisor review queue.'
        )
      )
    } finally {
      if (!signal?.aborted) {
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()

    void loadQueue(controller.signal)

    return () => controller.abort()
  }, [loadQueue])

  const shown = useMemo(() => {
    const query = search.trim().toLowerCase()

    return items.filter((item) => {
      if (
        statusFilter !== 'ALL' &&
        item.case_status !== statusFilter
      ) {
        return false
      }

      if (!query) return true

      const searchableText = [
        item.case_id,
        item.case_reference,
        item.case_title ?? '',
        item.symptom_text,
        item.equipment_class_id,
        item.subsystem_id ?? '',
      ]
        .join(' ')
        .toLowerCase()

      return searchableText.includes(query)
    })
  }, [items, search, statusFilter])

  return (
    <>
      <PageIntro
        title="Supervisor review queue"
        description="Review submitted operational cases, inspect their supporting evidence, and record decisions through the canonical lifecycle API."
      />

      <div className="queue-stack">
        <Panel
          eyebrow="CANONICAL REVIEW API"
          title={`Cases requiring review (${total})`}
          badge={
            <button
              type="button"
              className="button-light"
              onClick={() => void loadQueue()}
              disabled={loading}
            >
              <Icon name="refresh" />
              Refresh
            </button>
          }
        >
          <div
            className="queue-filter-bar"
            role="region"
            aria-label="Review queue filters"
          >
            <label className="field">
              <span>Search cases</span>

              <div className="input-icon">
                <Icon name="search" />

                <input
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Case ID, symptom, equipment…"
                />
              </div>
            </label>

            <label className="field">
              <span>Lifecycle status</span>

              <select
                value={statusFilter}
                onChange={(event) =>
                  setStatusFilter(
                    event.target.value as typeof statusFilter
                  )
                }
              >
                <option value="ALL">All requiring review</option>
                <option value="SUBMITTED">Submitted</option>
                <option value="UNDER_REVIEW">
                  Awaiting second review
                </option>
              </select>
            </label>
          </div>

          {error && (
            <div className="safety-banner critical" role="alert">
              <Icon name="alert" />
              <span>{error}</span>
            </div>
          )}

          {loading ? (
            <p role="status" className="muted-copy">
              Loading submitted cases…
            </p>
          ) : shown.length > 0 ? (
            <div className="queue-list">
              {shown.map((item) => (
                <div className="queue-row" key={item.case_id}>
                  <div className="q-id">
                    <strong>{item.case_reference}</strong>
                    <small>{item.case_id.slice(0, 8)}</small>
                  </div>

                  <span className="status-tag pending">
                    {statusLabel[item.case_status] ?? item.case_status}
                  </span>

                  <span className="q-equipment">
                    {item.equipment_class_id}
                    {item.subsystem_id
                      ? ` · Subsystem ${item.subsystem_id}`
                      : ''}
                    <small>
                      {item.risk_tier.replace('_', ' ')}
                    </small>
                  </span>

                  <span className="q-issue">
                    {item.case_title || item.symptom_text}
                  </span>

                  <span className="q-by">
                    {item.approval_count}/{item.required_approvals} approvals
                    <small>Cycle {item.review_cycle}</small>
                  </span>

                  <div className="q-action">
                    <Link
                      to={`/supervisor/decide/${item.case_id}`}
                      className="button-primary"
                    >
                      Review case
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState
              title={
                error
                  ? 'Queue unavailable'
                  : items.length
                    ? 'No matching cases'
                    : 'Review queue is clear'
              }
              text={
                error
                  ? 'Resolve the access or connection issue and retry.'
                  : items.length
                    ? 'Adjust the search or lifecycle filter.'
                    : 'Submitted cases will appear here when they require supervisor review.'
              }
            />
          )}

          <p className="muted-copy">
            Showing {shown.length} of {total} submitted or under-review cases.
            Decisions are saved by the backend, not local UI state.
          </p>
        </Panel>

        <Panel
          eyebrow="VERIFIED KNOWLEDGE"
          title={`Verified cases available for lifecycle review (${verifiedItems.length})`}
          subtitle="Open a verified case to inspect its history and revoke it when the backend authorizes that action."
        >
          {verifiedError && (
            <div className="safety-banner critical" role="alert">
              <Icon name="alert" />
              <span>{verifiedError}</span>
            </div>
          )}

          {loading ? (
            <p role="status" className="muted-copy">
              Loading verified cases…
            </p>
          ) : verifiedItems.length > 0 ? (
            <div className="queue-list">
              {verifiedItems.map((item) => (
                <div className="queue-row" key={item.case_id}>
                  <div className="q-id">
                    <strong>{item.case_reference}</strong>
                    <small>{item.case_id.slice(0, 8)}</small>
                  </div>

                  <span className="status-tag approved">
                    Verified
                  </span>

                  <span className="q-equipment">
                    {item.equipment_class_id}
                    {item.subsystem_id
                      ? ` · Subsystem ${item.subsystem_id}`
                      : ''}
                    <small>
                      {item.risk_tier.replace('_', ' ')}
                    </small>
                  </span>

                  <span className="q-issue">
                    {item.case_title || item.symptom_text}
                  </span>

                  <span className="q-by">
                    {item.approval_count}/{item.required_approvals} approvals
                    <small>Cycle {item.review_cycle}</small>
                  </span>

                  <div className="q-action">
                    <Link
                      to={`/supervisor/decide/${item.case_id}`}
                      className="button-light"
                    >
                      Inspect / revoke
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            !verifiedError && (
              <EmptyState
                title="No verified cases returned"
                text="Verified cases will appear here when available for lifecycle review."
              />
            )
          )}
        </Panel>
      </div>
    </>
  )
}
