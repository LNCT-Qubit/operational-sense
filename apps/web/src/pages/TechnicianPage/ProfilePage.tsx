import { getCurrentUser } from '../../api/session';
import { Icon } from '../../component/technicainComponent/Icons';
import { PageIntro } from './shared';

export function ProfilePage({ online }: { online: boolean }) {
  const user = getCurrentUser();
  const initial = (user?.name?.[0] ?? 'T').toUpperCase();

  return (
    <>
      <PageIntro title="Technician profile" description="View technician details and connection status." />
      <section className="panel profile-card">
        <div className="profile-main">
          <div className="profile-avatar">{initial}</div>
          <div>
            <h2>{user?.name ?? 'Technician account'}</h2>
            <p><Icon name="gear" /> Role: {user?.role ?? 'TECHNICIAN'}</p>
            <span className={online ? 'profile-online' : 'profile-offline'}>
              <i />
              {online ? 'Online' : 'Offline'}
            </span>
          </div>
          <span className="signed-in">
            <Icon name="info" /> {user ? 'Profile active' : 'Session unavailable'}
          </span>
        </div>
        <div className="contact-section">
          <div className="contact-title">
            <Icon name="user" />
            <div>
              <h3>Account details</h3>
              <p>Authenticated technician details from the sign-in service.</p>
            </div>
          </div>
          <div className="contact-row">
            <Icon name="mail" />
            <strong>Email</strong>
            <span>{user?.email ?? 'Not signed in'}</span>
          </div>
          <div className="contact-row">
            <Icon name="gear" />
            <strong>User ID</strong>
            <span>{user?.id ?? '—'}</span>
          </div>
        </div>
      </section>
    </>
  );
}
