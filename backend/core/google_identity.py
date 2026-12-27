"""Verify a Google Identity Services ID token (the `credential` from "Sign in with Google").

A token is accepted only if all of these hold:
- Google's current keys sign it;
- its audience is our GOOGLE_CLIENT_ID;
- its issuer is accounts.google.com;
- it hasn't expired;
- it carries a verified email.

The key source is injectable so tests can sign their own tokens and exercise the same
checks; production fetches Google's published certificates and caches them for as long as
Google's Cache-Control allows.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Callable, Mapping

import requests
from google.auth import exceptions as google_exceptions
from google.auth import jwt

GOOGLE_CERTS_URL = 'https://www.googleapis.com/oauth2/v1/certs'
GOOGLE_ISSUERS = frozenset({'accounts.google.com', 'https://accounts.google.com'})
CLOCK_SKEW_SECONDS = 10


class InvalidGoogleToken(Exception):
    """The token was rejected. `reason` is a short code that is safe to log (never the token)."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class GoogleCerts:
    """Google's public signing certificates, cached per their Cache-Control max-age.

    A forced refresh (a token names a key id we don't have) happens at most once per
    FORCED_REFRESH_SECONDS, whatever the key id, so a stream of made-up key ids can't make us
    hammer Google. Inside the window the cached set is returned and such a token fails."""

    FORCED_REFRESH_SECONDS = 60.0

    def __init__(self, url: str = GOOGLE_CERTS_URL, timeout: float = 5.0, clock=time.monotonic):
        self.url, self.timeout, self.clock = url, timeout, clock
        self._certs: dict[str, str] = {}
        self._expires = 0.0
        self._fetched_at: float | None = None
        self._lock = threading.Lock()

    def __call__(self, force: bool = False) -> Mapping[str, str]:
        with self._lock:
            now = self.clock()
            stale = now >= self._expires
            may_force = self._fetched_at is None or now - self._fetched_at >= self.FORCED_REFRESH_SECONDS
            if stale or (force and may_force):
                response = requests.get(self.url, timeout=self.timeout)
                response.raise_for_status()
                match = re.search(r'max-age=(\d+)', response.headers.get('Cache-Control', ''))
                self._certs = response.json()
                self._fetched_at = now
                self._expires = now + (int(match.group(1)) if match else 3600)
            return self._certs


class GoogleTokenVerifier:
    def __init__(self, client_id: str, certs: Callable[..., Mapping[str, str]] | None = None):
        if not client_id:
            raise ValueError('GOOGLE_CLIENT_ID is required')
        self.client_id = client_id
        self.certs = certs or GoogleCerts()

    def _decode(self, token: str, force: bool) -> dict:
        return jwt.decode(token, certs=self.certs(force=force), audience=self.client_id,
                          clock_skew_in_seconds=CLOCK_SKEW_SECONDS)

    def __call__(self, token: str) -> dict:
        if not isinstance(token, str) or not token or len(token) > 8192:
            raise InvalidGoogleToken('missing')
        try:
            try:
                claims = self._decode(token, force=False)
            except google_exceptions.MalformedError as error:
                if 'Certificate for key id' not in str(error):
                    raise
                claims = self._decode(token, force=True)  # Google rotated its keys since we cached them
        except google_exceptions.InvalidValue as error:
            message = str(error)
            raise InvalidGoogleToken('expired' if 'expired' in message
                                     else 'audience' if 'audience' in message else 'invalid') from None
        except (google_exceptions.GoogleAuthError, ValueError):
            raise InvalidGoogleToken('invalid') from None
        except requests.RequestException:
            raise InvalidGoogleToken('certs-unavailable') from None
        if claims.get('iss') not in GOOGLE_ISSUERS:
            raise InvalidGoogleToken('issuer')
        if claims.get('email_verified') is not True:
            raise InvalidGoogleToken('email-unverified')
        if not claims.get('sub') or not claims.get('email'):
            raise InvalidGoogleToken('invalid')
        return claims
