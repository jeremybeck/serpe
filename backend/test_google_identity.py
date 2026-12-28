"""A03: Google ID-token verification with a stand-in key source (no network, no Client ID)."""
import time

import pytest
import requests

from accounts_testkit import CLIENT_ID, FakeGoogle
from core.google_identity import GoogleCerts, GoogleTokenVerifier, InvalidGoogleToken


@pytest.fixture
def google():
    return FakeGoogle()


def reject(verifier, token):
    with pytest.raises(InvalidGoogleToken) as caught:
        verifier(token)
    return caught.value.reason


def test_good_token_returns_its_claims(google):
    claims = google.verifier()(google.token(sub='42', email='a@example.com'))
    assert claims['sub'] == '42' and claims['email'] == 'a@example.com' and claims['aud'] == CLIENT_ID


def test_bare_issuer_is_accepted(google):
    assert google.verifier()(google.token(iss='accounts.google.com'))['sub']


def test_wrong_audience_is_rejected(google):
    assert reject(google.verifier(), google.token(aud='someone-else.apps.googleusercontent.com')) == 'audience'


def test_expired_token_is_rejected(google):
    now = int(time.time())
    assert reject(google.verifier(), google.token(iat=now - 7200, exp=now - 3600)) == 'expired'


def test_unverified_email_is_rejected(google):
    assert reject(google.verifier(), google.token(email_verified=False)) == 'email-unverified'
    assert reject(google.verifier(), google.token(email_verified='true')) == 'email-unverified'


def test_wrong_issuer_is_rejected(google):
    assert reject(google.verifier(), google.token(iss='https://evil.example.com')) == 'issuer'


def test_token_signed_by_another_key_is_rejected(google):
    impostor = FakeGoogle(key_id=google.key_id)  # same key id, different key
    assert reject(google.verifier(), impostor.token()) == 'invalid'


def test_garbage_and_missing_tokens_are_rejected(google):
    verifier = google.verifier()
    assert reject(verifier, 'not-a-jwt') == 'invalid'
    assert reject(verifier, '') == 'missing'
    assert reject(verifier, None) == 'missing'
    assert reject(verifier, 'x' * 9000) == 'missing'


def test_missing_sub_or_email_is_rejected(google):
    assert reject(google.verifier(), google.token(sub='')) == 'invalid'
    assert reject(google.verifier(), google.token(email='')) == 'invalid'


def test_unknown_key_id_refetches_certs_once(google):
    rotated = FakeGoogle(key_id='new-key')
    calls = []

    def certs(force=False):
        calls.append(force)
        return {rotated.key_id: rotated.public} if force else {google.key_id: google.public}

    assert GoogleTokenVerifier(CLIENT_ID, certs=certs)(rotated.token())['sub']
    assert calls == [False, True]


def test_cert_outage_is_reported_separately(google):
    def certs(force=False):
        raise requests.ConnectionError('down')
    assert reject(GoogleTokenVerifier(CLIENT_ID, certs=certs), google.token()) == 'certs-unavailable'


def test_client_id_is_required():
    with pytest.raises(ValueError):
        GoogleTokenVerifier('')


def test_google_certs_are_cached_per_max_age(monkeypatch):
    fetched = []

    class Response:
        headers = {'Cache-Control': 'public, max-age=120, must-revalidate'}
        def raise_for_status(self): pass
        def json(self): return {'k': 'cert'}

    monkeypatch.setattr(requests, 'get', lambda url, timeout: fetched.append(url) or Response())
    now = [0.0]
    certs = GoogleCerts(clock=lambda: now[0])
    assert certs() == {'k': 'cert'} and certs() == {'k': 'cert'}
    assert len(fetched) == 1
    now[0] = 119
    certs()
    assert len(fetched) == 1          # still within max-age=120
    now[0] = 120
    certs()
    assert len(fetched) == 2 and fetched[0] == 'https://www.googleapis.com/oauth2/v1/certs'


class FakeCertsEndpoint:
    """requests.get stand-in for Google's certs URL that counts fetches."""

    def __init__(self, certs):
        self.certs, self.fetches = certs, 0

    def __call__(self, url, timeout):
        self.fetches += 1
        certs = self.certs

        class Response:
            headers = {'Cache-Control': 'public, max-age=3600'}
            def raise_for_status(self): pass
            def json(self): return dict(certs)
        return Response()


def test_forced_refresh_happens_at_most_once_a_minute(monkeypatch):
    endpoint = FakeCertsEndpoint({'k': 'cert'})
    monkeypatch.setattr(requests, 'get', endpoint)
    now = [1000.0]
    certs = GoogleCerts(clock=lambda: now[0])
    certs()
    assert endpoint.fetches == 1
    now[0] += 30
    certs(force=True)
    certs(force=True)
    assert endpoint.fetches == 1          # inside the 60 s window: cached set, no call to Google
    now[0] += 31
    certs(force=True)
    assert endpoint.fetches == 2          # window over: one refetch
    certs(force=True)
    assert endpoint.fetches == 2


def test_unknown_key_ids_inside_the_window_fail_without_calling_google(google, monkeypatch):
    endpoint = FakeCertsEndpoint({google.key_id: google.public})
    monkeypatch.setattr(requests, 'get', endpoint)
    now = [1000.0]
    verifier = GoogleTokenVerifier(CLIENT_ID, certs=GoogleCerts(clock=lambda: now[0]))
    assert verifier(google.token())['sub']
    assert endpoint.fetches == 1
    strangers = [FakeGoogle(key_id=f'made-up-{n}') for n in range(4)]
    for stranger in strangers:            # within 60 s of the last fetch: 401, Google not called
        assert reject(verifier, stranger.token()) == 'invalid'
    assert endpoint.fetches == 1
    now[0] += 61
    for stranger in strangers:            # window over: exactly one refetch, whatever the kids
        assert reject(verifier, stranger.token()) == 'invalid'
    assert endpoint.fetches == 2
    assert verifier(google.token())['sub']  # real tokens still verify from the cache
    assert endpoint.fetches == 2


def test_a_google_outage_is_tried_once_per_window_not_once_per_sign_in(google, monkeypatch):
    """QA N4: the retry window starts at each attempt, not only after a success."""
    attempts = []
    up = [False]

    def get(url, timeout):
        attempts.append(url)
        if not up[0]:
            raise requests.ConnectionError('down')
        return FakeCertsEndpoint({google.key_id: google.public})(url, timeout)

    monkeypatch.setattr(requests, 'get', get)
    now = [1000.0]
    verifier = GoogleTokenVerifier(CLIENT_ID, certs=GoogleCerts(clock=lambda: now[0]))
    for _ in range(5):                    # Google down: one attempt, then 503s without calling it
        assert reject(verifier, google.token()) == 'certs-unavailable'
    for kid in ('made-up-1', 'made-up-2'):
        assert reject(verifier, FakeGoogle(key_id=kid).token()) == 'certs-unavailable'
    assert len(attempts) == 1
    now[0] += 61                          # next window: one more attempt, still down
    assert reject(verifier, google.token()) == 'certs-unavailable'
    assert reject(verifier, google.token()) == 'certs-unavailable'
    assert len(attempts) == 2
    up[0] = True
    now[0] += 61                          # Google back: sign-in recovers on the next window
    assert verifier(google.token())['sub']
    assert len(attempts) == 3
