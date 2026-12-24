import { Link, NavLink, useLocation, useNavigate } from 'react-router'
import { useEffect, useState } from 'react'
import { getReviewQueue } from '../../api/review'
import { clearSession, getCurrentUser } from '../../api/session'
import Brand from './Brand'
import { Icon } from './Icons'
import NetworkStatus from './NetworkStatus'
import { navLinks } from './nav'

export default function Header() {
  const navigate = useNavigate()
  const user = getCurrentUser()
  const { pathname } = useLocation()

  const [pendingCount, setPendingCount] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    void getReviewQueue({ limit: 1, offset: 0 }, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) {
          setPendingCount(result.total)
        }
      })
      .catch(() => {
        // Preserve the previous count if the request fails.
        // Avoid displaying an incorrect zero count.
      })

    return () => controller.abort()
  }, [pathname])

  const logout = () => {
    clearSession()
    navigate('/', { replace: true })
  }

  return (
    <aside className="sidebar" aria-label="Supervisor navigation">
      <div className="sidebar-brand">
        <Link
          to="/"
          style={{ textDecoration: 'none', color: 'inherit' }}
          title="Back to Landing Page"
        >
          <Brand />
        </Link>

        <div className="plant-pill">
          <Icon name="gear" />
          <span>LNCT Plant 04 · Shift B</span>
        </div>
      </div>

      <nav className="sidebar-nav" aria-label="Main navigation">
        {navLinks.map(({ to, label, icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              isActive ? 'sidebar-link active' : 'sidebar-link'
            }
          >
            <Icon name={icon} />
            <span>{label}</span>

            {to === '/supervisor/queue' && pendingCount > 0 && (
              <span className="nav-badge">{pendingCount}</span>
            )}
          </NavLink>
        ))}
      </nav>

      <div className="sidebar-telemetry">
        <div className="telemetry-row">
          <NetworkStatus />
          <span
            style={{
              color: 'var(--sidebar-muted)',
              fontSize: '10px',
              fontWeight: 700,
            }}
          >
            RBAC: Supervisor
          </span>
        </div>

        <div className="telemetry-meta">
          <span>RBAC: Supervisor Role</span>
          <span>Pending reviews: {pendingCount}</span>
        </div>

        <div className="sidebar-user">
          <div className="sidebar-user-info">
            <strong>{user?.name ?? 'Supervisor'}</strong>
            <span>{user?.email ?? 'Signed in'}</span>
          </div>

          {user && (
            <button
              type="button"
              className="logout-btn"
              onClick={logout}
              aria-label="Sign out"
            >
              Sign Out
            </button>
          )}
        </div>
      </div>
    </aside>
  )
}
