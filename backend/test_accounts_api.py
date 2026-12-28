"""A03: accounts endpoints against a real, runner-migrated PostGIS database.

Opt-in, like test_migrate.py: SERPE_MIGRATE_TEST_URL names a disposable server's `postgres`
database. The module creates its own database, migrates it with backend/migrate.py (so 012 goes
through the deploy runner), and drops it afterwards. Google is stood in for by
accounts_testkit.FakeGoogle: tokens are really signed and really verified.
"""
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

import pytest

psycopg = pytest.importorskip('psycopg')

ADMIN_URL = os.environ.get('SERPE_MIGRATE_TEST_URL')
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason='set SERPE_MIGRATE_TEST_URL to a disposable PostGIS server')

BASE = 'https://serpe.test'
ORIGIN = 'https://serpe.test'
SECRET = 's' * 48
DB = 'serpe_accounts_api_test'


@pytest.fixture(scope='module')
def db_url():
    import migrate
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'drop database if exists {DB} with (force)')
        admin.execute(f'create database {DB}')
    url = ADMIN_URL.rsplit('/', 1)[0] + '/' + DB
    with psycopg.connect(url, autocommit=True) as conn:
        executed = migrate.migrate(conn, migrate.discover(), log=lambda _: None)
    assert '012_accounts.sql' in [m.name for m in executed]
    yield url
    from core import road_repository
    road_repository.reset_engine_cache()
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'drop database if exists {DB} with (force)')


@pytest.fixture
def sql(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute('truncate users cascade')
        def run(query, *params):
            cursor = conn.execute(query, params or None)
            return cursor.fetchall() if cursor.description else None
        yield run


@pytest.fixture
def google():
    from accounts_testkit import FakeGoogle
    return FakeGoogle()


@pytest.fixture
def app(db_url, google, monkeypatch, sql):  # sql: every test starts with no users
    from core import road_repository
    monkeypatch.setenv('DATABASE_URL', db_url)
    monkeypatch.setenv('SESSION_SECRET', SECRET)
    monkeypatch.setenv('SERPE_CORS_ORIGINS', ORIGIN)
    monkeypatch.delenv('SERPE_COOKIE_SECURE', raising=False)
    road_repository.reset_engine_cache()
    from api.main import app as flask_app
    flask_app.config['GOOGLE_TOKEN_VERIFIER'] = google.verifier()
    yield flask_app
    flask_app.config.pop('GOOGLE_TOKEN_VERIFIER', None)
    road_repository.reset_engine_cache()


class Browser:
    """A Flask test client that behaves like the app's fetch(): same-origin, cookies kept."""

    def __init__(self, app):
        self.client = app.test_client()
        self.csrf = None

    def call(self, method, path, json=None, csrf=True, origin=ORIGIN, headers=None, **kw):
        h = dict(headers or {})
        if origin:
            h['Origin'] = origin
        if csrf and self.csrf and method not in ('GET', 'HEAD'):
            h['X-CSRF-Token'] = self.csrf
        return self.client.open(path, method=method, json=json, headers=h, base_url=BASE, **kw)

    def sign_in(self, token):
        response = self.call('POST', '/api/auth/google', json={'credential': token})
        if response.status_code == 200:
            self.csrf = response.get_json()['csrf_token']
        return response

    def cookie(self):
        found = self.client.get_cookie('__Host-serpe_session', domain='serpe.test')
        return found.value if found else None


@pytest.fixture
def browser(app):
    return Browser(app)


def set_cookie_header(response):
    return [v for k, v in response.headers.items() if k == 'Set-Cookie']


# --- sign-in ----------------------------------------------------------------------------------

def test_sign_in_sets_a_first_party_session_cookie(browser, google, sql):
    response = browser.sign_in(google.token(sub='111', email='a@example.com', name='Alex'))
    assert response.status_code == 200
    body = response.get_json()
    assert body['user'] == {'email': 'a@example.com', 'name': 'Alex', 'picture': 'https://example.com/p.png'}
    assert re.fullmatch(r'[0-9a-f]{64}', body['csrf_token'])
    [cookie] = set_cookie_header(response)
    assert cookie.startswith('__Host-serpe_session=')
    for attribute in ('Secure', 'HttpOnly', 'SameSite=Lax', 'Path=/', f'Max-Age={90 * 86400}'):
        assert attribute in cookie
    assert 'Domain=' not in cookie
    assert response.headers['Cache-Control'] == 'no-store'
    # The database keeps only a keyed hash of the cookie's token.
    token = browser.cookie()
    [(stored,)] = sql('select token_hash from user_sessions')
    assert stored != token and token not in stored and len(stored) == 64
    me = browser.call('GET', '/api/me').get_json()
    assert me['user']['email'] == 'a@example.com' and me['saved_count'] == 0 and me['csrf_token'] == body['csrf_token']


@pytest.mark.parametrize('claims, label', [
    ({'aud': 'other.apps.googleusercontent.com'}, 'wrong audience'),
    ({'iat': int(time.time()) - 7200, 'exp': int(time.time()) - 3600}, 'expired'),
    ({'email_verified': False}, 'unverified email'),
    ({'iss': 'https://evil.example.com'}, 'wrong issuer'),
])
def test_rejected_tokens_create_nothing(browser, google, sql, claims, label):
    response = browser.sign_in(google.token(**claims))
    assert response.status_code == 401, label
    assert response.get_json() == {'error': 'Google sign-in failed'}
    assert not set_cookie_header(response)
    assert sql('select count(*) from users') == [(0,)] and sql('select count(*) from user_sessions') == [(0,)]


def test_users_are_keyed_by_google_sub_not_email(browser, google, sql):
    browser.sign_in(google.token(sub='111', email='old@example.com'))
    browser.sign_in(google.token(sub='111', email='new@example.com', name='Renamed'))
    browser.sign_in(google.token(sub='222', email='new@example.com'))
    assert sql('select google_sub, email, name from users order by google_sub') == [
        ('111', 'new@example.com', 'Renamed'), ('222', 'new@example.com', 'Test Driver')]


def test_sign_in_needs_json_and_a_trusted_origin(browser, google, sql):
    assert browser.call('POST', '/api/auth/google', json={'credential': google.token()},
                        origin='https://evil.example.com').status_code == 403
    form = browser.call('POST', '/api/auth/google', data={'credential': google.token()})
    assert form.status_code == 400
    assert sql('select count(*) from users') == [(0,)]


def test_not_configured_is_503(browser, google, app, monkeypatch):
    monkeypatch.delenv('SESSION_SECRET')
    assert browser.sign_in(google.token()).status_code == 503
    monkeypatch.setenv('SESSION_SECRET', SECRET)
    app.config.pop('GOOGLE_TOKEN_VERIFIER')
    monkeypatch.delenv('GOOGLE_CLIENT_ID', raising=False)
    assert browser.sign_in(google.token()).status_code == 503


# --- auth required and CSRF -------------------------------------------------------------------

ENDPOINTS = [('GET', '/api/me', None), ('DELETE', '/api/me', None), ('GET', '/api/me/saved', None),
             ('PUT', '/api/me/saved/road-1', {}), ('DELETE', '/api/me/saved/road-1', None),
             ('POST', '/api/me/saved:merge', {'roads': []})]


@pytest.mark.parametrize('method, path, body', ENDPOINTS)
def test_auth_required(browser, method, path, body):
    response = browser.call(method, path, json=body)
    assert response.status_code == 401 and response.get_json() == {'error': 'Sign in required'}


@pytest.mark.parametrize('method, path, body', [e for e in ENDPOINTS if e[0] != 'GET'])
def test_writes_without_the_csrf_token_are_rejected(browser, google, sql, method, path, body):
    browser.sign_in(google.token())
    browser.call('PUT', '/api/me/saved/road-1', json={'name': 'Kept'})
    before = sql('select road_id, name from saved_roads'), sql('select count(*) from users')
    assert browser.call(method, path, json=body, csrf=False).status_code == 403
    assert browser.call(method, path, json=body, csrf=False, headers={'X-CSRF-Token': 'f' * 64}).status_code == 403
    assert browser.call(method, path, json=body, origin='https://evil.example.com').status_code == 403
    assert (sql('select road_id, name from saved_roads'), sql('select count(*) from users')) == before


@pytest.mark.parametrize('bad', ['\u00e9' * 64, 'F' * 64, 'f' * 63, 'f' * 65, ' ' + 'f' * 63, '\u00e9'])
def test_malformed_or_non_ascii_csrf_tokens_are_403_not_500(browser, google, sql, bad):
    browser.sign_in(google.token())
    for method, path, body in (('PUT', '/api/me/saved/r', {}), ('POST', '/api/auth/logout', None), ('DELETE', '/api/me', None)):
        response = browser.call(method, path, json=body, csrf=False, headers={'X-CSRF-Token': bad})
        assert response.status_code == 403, (method, path, response.status_code)
    assert sql('select count(*) from saved_roads') == [(0,)] and sql('select count(*) from user_sessions') == [(1,)]


def test_another_sessions_csrf_token_does_not_work(app, google):
    alice, mallory = Browser(app), Browser(app)
    alice.sign_in(google.token(sub='a'))
    mallory.sign_in(google.token(sub='m'))
    alice.csrf = mallory.csrf
    assert alice.call('PUT', '/api/me/saved/road-1', json={}).status_code == 403


def test_logout_requires_csrf_and_ends_the_session(browser, google, sql):
    browser.sign_in(google.token())
    assert browser.call('POST', '/api/auth/logout', csrf=False).status_code == 403
    response = browser.call('POST', '/api/auth/logout')
    assert response.status_code == 204
    assert any('__Host-serpe_session=;' in c and 'Max-Age=0' in c for c in set_cookie_header(response))
    assert sql('select count(*) from user_sessions') == [(0,)]
    assert browser.call('GET', '/api/me').status_code == 401
    assert browser.call('POST', '/api/auth/logout').status_code == 204  # idempotent


def test_a_stolen_cookie_stops_working_after_logout(app, google):
    phone = Browser(app)
    phone.sign_in(google.token())
    stolen = phone.cookie()
    phone.call('POST', '/api/auth/logout')
    thief = Browser(app)
    thief.client.set_cookie('__Host-serpe_session', stolen, domain='serpe.test', secure=True)
    assert thief.call('GET', '/api/me').status_code == 401


def test_expired_sessions_are_refused_and_live_ones_slide(browser, google, sql):
    browser.sign_in(google.token())
    sql("update user_sessions set expires_at = now() + interval '30 days'")  # last used 60 days ago
    response = browser.call('GET', '/api/me')
    assert response.status_code == 200 and set_cookie_header(response)  # refreshed
    [(expires,)] = sql('select expires_at from user_sessions')
    assert expires > datetime.now(timezone.utc) + timedelta(days=89)
    assert not set_cookie_header(browser.call('GET', '/api/me'))  # at most once a day
    sql("update user_sessions set expires_at = now() - interval '1 second'")
    assert browser.call('GET', '/api/me').status_code == 401


# --- saved roads ------------------------------------------------------------------------------

def test_save_list_and_remove(browser, google):
    browser.sign_in(google.token())
    first = browser.call('PUT', '/api/me/saved/sec-1', json={'name': 'Lookout', 'subtitle': 'CO-74', 'center': [-105.2, 39.7]})
    assert first.status_code == 201
    saved_at = first.get_json()['road']['saved_at']
    time.sleep(0.01)
    browser.call('PUT', '/api/me/saved/sec-2', json={'name': 'Trail Ridge'})
    again = browser.call('PUT', '/api/me/saved/sec-1', json={'name': 'Lookout Mountain'})
    assert again.status_code == 200
    assert again.get_json()['road'] == {'id': 'sec-1', 'name': 'Lookout Mountain', 'subtitle': 'CO-74',
                                        'center': [-105.2, 39.7], 'saved_at': saved_at}  # first date kept
    listed = browser.call('GET', '/api/me/saved').get_json()['roads']
    assert [r['id'] for r in listed] == ['sec-2', 'sec-1']  # newest first
    assert browser.call('DELETE', '/api/me/saved/sec-2').status_code == 204
    assert browser.call('DELETE', '/api/me/saved/sec-2').status_code == 204  # idempotent
    assert [r['id'] for r in browser.call('GET', '/api/me/saved').get_json()['roads']] == ['sec-1']
    assert browser.call('GET', '/api/me').get_json()['saved_count'] == 1


@pytest.mark.parametrize('body', [{'center': [1]}, {'center': [200, 0]}, {'center': ['a', 'b']},
                                  {'center': [True, 1]}, {'name': 5}])
def test_save_validates_its_body(browser, google, body):
    browser.sign_in(google.token())
    assert browser.call('PUT', '/api/me/saved/sec-1', json=body).status_code == 400


def test_road_ids_with_slashes_and_odd_characters(browser, google):
    browser.sign_in(google.token())
    assert browser.call('PUT', '/api/me/saved/way/123:4', json={}).status_code == 201
    assert browser.call('GET', '/api/me/saved').get_json()['roads'][0]['id'] == 'way/123:4'
    assert browser.call('PUT', '/api/me/saved/' + 'x' * 201, json={}).status_code == 400


def test_users_only_see_their_own_saves(app, google):
    alice, bob = Browser(app), Browser(app)
    alice.sign_in(google.token(sub='a'))
    bob.sign_in(google.token(sub='b'))
    alice.call('PUT', '/api/me/saved/sec-1', json={})
    assert bob.call('GET', '/api/me/saved').get_json()['roads'] == []
    bob.call('DELETE', '/api/me/saved/sec-1')
    assert len(alice.call('GET', '/api/me/saved').get_json()['roads']) == 1


def test_merge_is_a_union_keeping_the_earliest_date_and_is_idempotent(browser, google):
    browser.sign_in(google.token())
    browser.call('PUT', '/api/me/saved/both', json={'name': 'Account name'})
    browser.call('PUT', '/api/me/saved/account-only', json={})
    device = [
        {'id': 'both', 'name': 'Device name', 'subtitle': 'Sub', 'center': [-105, 39], 'saved_at': '2026-01-02T03:04:05Z'},
        {'id': 'device-only', 'name': 'Phone road', 'saved_at': '2026-06-01T00:00:00.000Z', 'path': '/road/device-only'},
        {'id': 'device-only', 'saved_at': '2026-05-01T00:00:00Z'},      # duplicate on the device: earlier wins
        {'id': 'future', 'saved_at': '2999-01-01T00:00:00Z'},          # bad clock: clamped to now
    ]
    first = browser.call('POST', '/api/me/saved:merge', json={'roads': device})
    assert first.status_code == 200
    body = first.get_json()
    assert body['added'] == 2
    roads = {r['id']: r for r in body['roads']}
    assert set(roads) == {'both', 'account-only', 'device-only', 'future'}
    assert roads['both']['saved_at'] == '2026-01-02T03:04:05Z'           # earlier device date wins
    assert roads['both']['name'] == 'Account name' and roads['both']['subtitle'] == 'Sub'  # gaps filled only
    assert roads['device-only']['saved_at'] == '2026-05-01T00:00:00Z'
    assert roads['future']['saved_at'] <= datetime.now(timezone.utc).isoformat()
    second = browser.call('POST', '/api/me/saved:merge', json={'roads': device}).get_json()
    assert second['added'] == 0 and second['roads'] == body['roads']   # retried merge changes nothing


@pytest.mark.parametrize('body', [None, {}, {'roads': 'x'}, {'roads': [{'id': ''}]},
                                  {'roads': [{'id': 'a', 'saved_at': 'yesterday'}]},
                                  {'roads': [{'id': 'a'}] * 1001},
                                  {'roads': [{'id': 'ok'}, {'id': 'bad', 'center': [1, 2, 3]}]}])
def test_merge_validates_everything_before_writing(browser, google, sql, body):
    browser.sign_in(google.token())
    assert browser.call('POST', '/api/me/saved:merge', json=body).status_code == 400
    assert sql('select count(*) from saved_roads') == [(0,)]


# --- delete account ---------------------------------------------------------------------------

def test_delete_account_cascades_to_saves_and_sessions(app, google, sql):
    phone, laptop, other = Browser(app), Browser(app), Browser(app)
    phone.sign_in(google.token(sub='me'))
    laptop.sign_in(google.token(sub='me'))
    other.sign_in(google.token(sub='someone-else'))
    phone.call('POST', '/api/me/saved:merge', json={'roads': [{'id': 'a'}, {'id': 'b'}]})
    other.call('PUT', '/api/me/saved/c', json={})
    response = phone.call('DELETE', '/api/me')
    assert response.status_code == 204
    assert any(c.startswith('__Host-serpe_session=;') for c in set_cookie_header(response))
    assert sql('select google_sub from users') == [('someone-else',)]
    assert sql('select road_id from saved_roads') == [('c',)]
    assert sql('select count(*) from user_sessions') == [(1,)]
    assert phone.call('GET', '/api/me').status_code == 401
    assert laptop.call('GET', '/api/me').status_code == 401   # every session of that user is gone
    assert other.call('GET', '/api/me').status_code == 200


# --- redirect mode (GIS ux_mode=redirect) -----------------------------------------------------

def test_redirect_mode_checks_googles_double_submit_cookie(browser, google, sql):
    def post(cookie, field, token):
        browser.client.set_cookie('g_csrf_token', cookie, domain='serpe.test')
        return browser.call('POST', '/api/auth/google/redirect', origin='https://accounts.google.com',
                            data={'credential': token, 'g_csrf_token': field})
    assert post('abc', 'xyz', google.token()).status_code == 403
    assert post('', '', google.token()).status_code == 403
    assert post('abc', '\u00e9\u00e9\u00e9', google.token()).status_code == 403  # non-ASCII field: 403, not 500
    assert post('\u00e9', 'abc', google.token()).status_code == 403
    failed = post('abc', 'abc', google.token(aud='other'))
    assert failed.status_code == 303 and failed.headers['Location'] == '/?signin=failed'
    assert sql('select count(*) from users') == [(0,)]
    ok = post('abc', 'abc', google.token())
    assert ok.status_code == 303 and ok.headers['Location'] == '/?signin=ok'
    assert any(c.startswith('__Host-serpe_session=') and 'SameSite=Lax' in c for c in set_cookie_header(ok))
    assert browser.call('GET', '/api/me').status_code == 200


# --- privacy ----------------------------------------------------------------------------------

def test_no_user_data_in_logs(app, google, caplog):
    caplog.set_level(logging.DEBUG)
    phone = Browser(app)
    token = google.token(sub='sub-9876543210', email='private.person@example.com', name='Private Person')
    phone.sign_in(token)
    phone.call('POST', '/api/me/saved:merge', json={'roads': [{'id': 'road-x', 'name': 'Secret Lane'}]})
    phone.call('GET', '/api/me')
    phone.sign_in(google.token(aud='wrong'))
    phone.call('DELETE', '/api/me')
    logged = '\n'.join(r.getMessage() for r in caplog.records)
    assert 'google sign-in ok' in logged and 'google sign-in rejected: audience' in logged
    for secret in ('sub-9876543210', 'private.person@example.com', 'Private Person', token[:40], phone.csrf):
        assert secret not in logged
