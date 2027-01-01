import { authApi } from './api';

const OAUTH_STATE_KEY = 'inviq_google_oauth_state';
let cachedClientId = null;
let pendingConfigPromise = null;

/**
 * Resolve Google OAuth Client ID from Vite build env or backend /api/config/public.
 * Caches the resolved ID in memory for subsequent calls.
 */
export async function resolveGoogleClientId() {
  const envClientId = (import.meta.env.VITE_GOOGLE_CLIENT_ID || '').trim();
  if (envClientId) {
    return envClientId;
  }
  if (cachedClientId) {
    return cachedClientId;
  }
  if (!pendingConfigPromise) {
    pendingConfigPromise = authApi
      .getPublicConfig()
      .then((res) => {
        const id = (res?.data?.google_client_id || '').trim();
        if (id) {
          cachedClientId = id;
        }
        return id;
      })
      .finally(() => {
        pendingConfigPromise = null;
      });
  }
  return pendingConfigPromise;
}

/**
 * Start Google OAuth login/signup redirect using runtime-configured Client ID
 * and a session-bound CSRF state parameter.
 */
export async function startGoogleOAuth(redirectPathname = window.location.pathname) {
  const clientId = await resolveGoogleClientId();
  if (!clientId) {
    throw new Error('Google Sign-In is not configured on this server.');
  }

  const stateBytes = new Uint8Array(16);
  window.crypto.getRandomValues(stateBytes);
  const state = Array.from(stateBytes, (b) => b.toString(16).padStart(2, '0')).join('');
  sessionStorage.setItem(OAUTH_STATE_KEY, state);

  const redirectUri = `${window.location.origin}${redirectPathname}`;
  const params = new URLSearchParams({
    client_id: clientId,
    redirect_uri: redirectUri,
    response_type: 'token',
    scope: 'openid email profile',
    prompt: 'select_account',
    state,
  });

  window.location.href = `https://accounts.google.com/o/oauth2/v2/auth?${params.toString()}`;
}

/**
 * Parse and clear a Google OAuth token from window.location.hash, validating CSRF state.
 * Returns { token, error } when a hash callback is present, or null otherwise.
 */
export function consumeGoogleOAuthHash() {
  if (!window.location.hash) {
    return null;
  }

  const hashParams = new URLSearchParams(window.location.hash.substring(1));
  const oauthError = hashParams.get('error');
  const token = hashParams.get('access_token') || hashParams.get('id_token');
  if (!token && !oauthError) {
    return null;
  }

  const returnedState = hashParams.get('state');
  const expectedState = sessionStorage.getItem(OAUTH_STATE_KEY);
  sessionStorage.removeItem(OAUTH_STATE_KEY);
  window.history.replaceState(null, '', window.location.pathname);

  if (oauthError) {
    return { token: null, error: 'Google sign-in was cancelled or denied.' };
  }
  if (!expectedState || returnedState !== expectedState) {
    return { token: null, error: 'Google sign-in state mismatch. Please try again.' };
  }

  return { token, error: null };
}
