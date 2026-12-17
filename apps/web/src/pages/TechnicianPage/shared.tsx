import { Icon } from '../../component/technicainComponent/Icons';

export function PageIntro({ title, description }: { title: string; description: string }) {
  return (
    <div className="page-intro">
      <div>
        <span className="eyebrow">WORKSHOP NOTE / TECHNICIAN</span>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
    </div>
  );
}

export function Field({
  label,
  value,
  onChange,
  placeholder,
  multiline = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  multiline?: boolean;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      {multiline ? (
        <textarea value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} />
      ) : (
        <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} />
      )}
    </label>
  );
}

export function StorageAlertBanner({
  message,
  onDismiss,
}: {
  message: string;
  onDismiss?: () => void;
}) {
  return (
    <div
      role="alert"
      style={{
        display: 'flex',
        alignItems: 'flex-start',
        gap: '10px',
        marginBottom: '16px',
        padding: '12px 14px',
        border: '1px solid rgb(180 35 24 / 24%)',
        borderRadius: '10px',
        background: 'var(--red-soft)',
        color: 'var(--red)',
        fontSize: '12px',
        lineHeight: 1.45,
      }}
    >
      <Icon name="alert" style={{ width: '17px', height: '17px', flexShrink: 0, marginTop: '1px' }} />
      <span style={{ flex: 1, fontWeight: 600 }}>{message}</span>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss storage alert"
          style={{ background: 'transparent', color: 'var(--red)', padding: '2px 4px', lineHeight: 1, fontWeight: 700 }}
        >
          ×
        </button>
      )}
    </div>
  );
}
