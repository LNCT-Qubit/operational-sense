import { Icon } from './Icons'

export default function Brand() {
  return (
    <div className="brand-lockup">
      <span className="brand-symbol"><Icon name="gear" /></span>
      <span className="brand-words">
        <strong>
          OPERATIONAL SENSE
          <span className="role-badge">SUP</span>
        </strong>
        <small>Supervisor Console</small>
      </span>
    </div>
  )
}
