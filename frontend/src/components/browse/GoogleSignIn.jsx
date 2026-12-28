import React, { useEffect, useRef, useState } from 'react';
import { LOGIN_URI_PATH } from '../../services/accountApi';

// Accounts v1 (A04, ruling §5): Google's own button, rendered by Google Identity Services and never
// drawn by Serpe. One Tap is off (owner decision §7.1): this file never calls prompt().
const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID || '';
const GIS_SRC = 'https://accounts.google.com/gsi/client';

/** No Client ID yet (INT-87): every sign-in surface is left out; saving works on the device. */
export const signInAvailable = () => !!CLIENT_ID;

/** An app launched from the Home Screen (iOS) or installed (desktop/Android). */
export const isInstalled = () => window.matchMedia?.('(display-mode: standalone)').matches === true || navigator.standalone === true;

/** Pop-up everywhere. The installed app switches to GIS redirect mode only if the slice 05 phone check finds
 *  the pop-up failing there: then set VITE_GIS_INSTALLED_MODE=redirect and rebuild; nothing else changes. */
export const uxMode = () => (isInstalled() && import.meta.env.VITE_GIS_INSTALLED_MODE === 'redirect' ? 'redirect' : 'popup');

let loading = null, initialized = false, onCredential = null;

export function loadGis() {
  if (!CLIENT_ID) return Promise.reject(new Error('no client id'));
  if (window.google?.accounts?.id) return Promise.resolve(window.google);
  loading ||= new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = GIS_SRC; script.async = true; script.defer = true;
    script.onload = () => (window.google?.accounts?.id ? resolve(window.google) : reject(new Error('gis missing')));
    script.onerror = () => { loading = null; script.remove(); reject(new Error('gis failed')); };
    document.head.appendChild(script);
  });
  return loading;
}

/** The account layer registers where a pop-up credential goes. */
export function setCredentialHandler(handler) { onCredential = handler; }

function initialize(google) {
  if (initialized) return;
  initialized = true;
  const mode = uxMode();
  google.accounts.id.initialize({
    client_id: CLIENT_ID,
    callback: response => onCredential?.(response.credential),
    auto_select: false,
    ux_mode: mode,
    ...(mode === 'redirect' ? { login_uri: new URL(LOGIN_URI_PATH, window.location.origin).href } : {}),
  });
}

/** Ruling §5: outline, large (40 px), pill, "Sign in with Google", logo left, container width (max 400), in a 44 px area. */
export function GoogleButton() {
  const ref = useRef(null), [state, setState] = useState('loading');
  useEffect(() => {
    let alive = true;
    loadGis().then(google => {
      if (!alive || !ref.current) return;
      initialize(google);
      google.accounts.id.renderButton(ref.current, { type: 'standard', theme: 'outline', size: 'large', shape: 'pill',
        text: 'signin_with', logo_alignment: 'left', width: Math.min(400, Math.max(200, Math.round(ref.current.offsetWidth))) });
      setState('ready');
    }).catch(() => { if (alive) setState('failed'); });
    return () => { alive = false; };
  }, []);
  return <div className="account-google" data-state={state}>
    <div className="account-google-button" ref={ref} />
    {state === 'failed' && <p className="account-google-failed" role="status">Google sign-in couldn't load. Check your connection and try again.</p>}
  </div>;
}

/** Ruling §4: after deleting the account the Google grant is revoked, so the next sign-in asks for consent again. */
export function revokeGoogle(hint) {
  return loadGis().then(google => new Promise(resolve => {
    try { google.accounts.id.revoke(hint, () => resolve(true)); } catch { resolve(false); }
    setTimeout(() => resolve(false), 5000);
  })).catch(() => false);
}

/** Google's guidance for sign-out: don't let the next visit auto-select this account. */
export function forgetGoogleSelection() {
  try { window.google?.accounts?.id?.disableAutoSelect(); } catch { /* GIS not loaded: nothing to forget */ }
}
