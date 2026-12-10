import type { AuthUser, LoginResult } from './auth';

const SESSION_KEY = 'opsense_auth_session';
let session: LoginResult | null = null;

function loadStoredSession(): LoginResult | null {
  try {
    const raw = typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(SESSION_KEY) : null;
    if (!raw) return null;
    return JSON.parse(raw) as LoginResult;
  } catch {
    return null;
  }
}

export function setSession(result: LoginResult): void {
  session = result;
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.setItem(SESSION_KEY, JSON.stringify(result));
    }
  } catch {
    // Ignore storage quota or private-mode errors
  }
}

export function clearSession(): void {
  session = null;
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.removeItem(SESSION_KEY);
    }
  } catch {
    // Ignore storage errors
  }
}

export function getCurrentUser(): AuthUser | null {
  return getSessionIfValid()?.user ?? null;
}

export function getAccessToken(): string | null {
  return getSessionIfValid()?.accessToken ?? null;
}

function getSessionIfValid(): LoginResult | null {
  if (!session) {
    session = loadStoredSession();
  }
  if (session && session.expiresAt <= Date.now()) {
    clearSession();
  }
  return session;
}

export function getSessionUser(): AuthUser | null {
  return getSessionIfValid()?.user ?? null;
}
