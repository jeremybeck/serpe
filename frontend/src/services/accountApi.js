// Accounts v1 (A04): the app side of docs/accounts-api.md.
// Account calls go to VITE_ACCOUNT_API_URL (same origin, "/api" on Render via the account-only
// rewrites in render.yaml), so the session cookie is first-party. Browse keeps VITE_API_URL.
const BASE = (import.meta.env.VITE_ACCOUNT_API_URL || '/api').replace(/\/$/, '');

let csrf = null; // returned by sign-in and GET /api/me; required on every write

export class AccountError extends Error {
  constructor(status, message) { super(message || `Account request failed (${status})`); this.status = status; }
}

async function call(method, path, body) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (csrf && method !== 'GET') headers['X-CSRF-Token'] = csrf;
  let response;
  try {
    response = await fetch(BASE + path, { method, headers, credentials: 'same-origin', cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new AccountError(0, 'offline');
  }
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) throw new AccountError(response.status, data?.error);
  return data;
}

/** The signed-in user, or null when signed out. Throws on network or server errors. */
export async function getMe() {
  try {
    const data = await call('GET', '/me');
    csrf = data.csrf_token;
    return { ...data.user, savedCount: data.saved_count };
  } catch (error) {
    if (error.status === 401) { csrf = null; return null; }
    throw error;
  }
}

export async function signInWithGoogle(credential) {
  const data = await call('POST', '/auth/google', { credential });
  csrf = data.csrf_token;
  return data.user;
}

export async function signOut() {
  try { await call('POST', '/auth/logout'); } finally { csrf = null; }
}

export async function deleteAccount() {
  await call('DELETE', '/me');
  csrf = null;
}

export const listSaved = async () => (await call('GET', '/me/saved')).roads;
export const saveRoad = async road => (await call('PUT', `/me/saved/${encodeURIComponent(road.id)}`,
  { name: road.name ?? null, subtitle: road.subtitle ?? null, center: road.center ?? null })).road;
export const unsaveRoad = async id => { await call('DELETE', `/me/saved/${encodeURIComponent(id)}`); };
/** Union with the account; a road in both keeps the earlier date. Idempotent, so safe to retry. */
export const mergeSaved = async roads => call('POST', '/me/saved:merge', { roads });

export const LOGIN_URI_PATH = `${BASE}/auth/google/redirect`;
