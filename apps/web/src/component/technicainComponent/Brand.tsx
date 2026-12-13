import { Icon } from './Icons';

export function Brand() {
  return (
    <div className="brand-lockup">
      <span className="brand-symbol"><Icon name="gear" /></span>
      <span className="brand-words">
        <strong>
          OPERATIONAL SENSE
          <span className="role-badge">TECH</span>
        </strong>
        <small>Technician PWA</small>
      </span>
    </div>
  );
}
