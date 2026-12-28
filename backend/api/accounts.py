"""Accounts v1 (A03): Google sign-in, server sessions and each user's saved roads.

Session: a random 256-bit token in an httpOnly, Secure, SameSite=Lax cookie. The database
stores only HMAC-SHA256(SESSION_SECRET, token). Sessions last 90 days from the last use (refreshed
at most once a day). Sign-out and account deletion delete the row, so they take effect at once.

CSRF: every write needs a trusted Origin (when the browser sends one) and, once signed in,
an X-CSRF-Token header equal to HMAC(SESSION_SECRET, "csrf:" + token). The app reads that value
from POST /api/auth/google or GET /api/me. A cross-site page can neither read it nor send the
cookie on a cross-site POST (SameSite=Lax). The GIS redirect-mode callback is a cross-site form POST
from accounts.google.com; it is protected by Google's g_csrf_token double-submit cookie instead.

Bearer fallback: if the static site's /api rewrite on Render turns out to drop Set-Cookie, the
same token can be returned in the sign-in response and sent as `Authorization: Bearer <token>`.
_request_token() is the only reader, and a bearer token needs no CSRF header (browsers never
attach it on their own).

Logs: never the token, the Google credential, the email, the name or the Google sub.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import math
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, make_response, redirect, request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from core import road_repository
from core.google_identity import GoogleTokenVerifier, InvalidGoogleToken

api = Blueprint('accounts', __name__)
LOGGER = logging.getLogger(__name__)

SESSION_DAYS = 90
REFRESH_AFTER = timedelta(days=1)
MAX_MERGE = 1000
MAX_TEXT = 300
ROAD_ID_MAX = 200
CSRF_HEADER = 'X-CSRF-Token'


class AccountsError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


@api.errorhandler(AccountsError)
def _accounts_error(error):
    return jsonify({'error': error.message}), error.status


@api.errorhandler(SQLAlchemyError)
def _database_error(error):
    LOGGER.error('accounts database error: %s', type(error).__name__)
    return jsonify({'error': 'Accounts are temporarily unavailable'}), 503


@api.after_request
def _private(response):
    response.headers['Cache-Control'] = 'no-store'
    response.vary.add('Cookie')
    return response


# --- settings ---------------------------------------------------------------------------------

def _secret() -> bytes:
    secret = os.environ.get('SESSION_SECRET', '')
    if len(secret) < 32:
        raise AccountsError(503, 'Sign-in is not configured')
    return secret.encode()


def _secure_cookie() -> bool:
    return os.environ.get('SERPE_COOKIE_SECURE', 'true').lower() != 'false'


def _cookie_name() -> str:
    # __Host- binds the cookie to this exact host, path / and HTTPS. Local http dev can't use it.
    return '__Host-serpe_session' if _secure_cookie() else 'serpe_session'


def _verifier():
    injected = current_app.config.get('GOOGLE_TOKEN_VERIFIER')
    if injected is not None:
        return injected
    client_id = os.environ.get('GOOGLE_CLIENT_ID', '')
    if not client_id:
        raise AccountsError(503, 'Sign-in is not configured')
    cached = current_app.extensions.get('serpe_google_verifier')
    if cached is None or cached.client_id != client_id:
        cached = current_app.extensions['serpe_google_verifier'] = GoogleTokenVerifier(client_id)
    return cached


def _trusted_origins() -> set[str]:
    configured = os.environ.get('SERPE_CORS_ORIGINS') or 'http://localhost:3000'
    origins = {o.strip().rstrip('/') for o in configured.split(',') if o.strip() and o.strip() != '*'}
    origins.add(request.host_url.rstrip('/'))
    return origins


def _check_origin() -> None:
    origin = request.headers.get('Origin')
    if origin is not None and origin.rstrip('/') not in _trusted_origins():
        raise AccountsError(403, 'Request origin not allowed')


# --- sessions ---------------------------------------------------------------------------------

def _digest(label: str, token: str) -> str:
    return hmac.new(_secret(), f'{label}:{token}'.encode(), hashlib.sha256).hexdigest()


def _csrf_for(token: str) -> str:
    return _digest('csrf', token)


CSRF_SHAPE = re.compile(r'[0-9a-f]{64}')


def _csrf_ok(token: str) -> bool:
    """The X-CSRF-Token header matches this session's token. Anything not shaped like one
    (missing, non-ASCII, wrong length) is refused before the constant-time compare, which would
    raise TypeError on non-ASCII str and turn a forgery attempt into a 500."""
    sent = request.headers.get(CSRF_HEADER, '')
    return bool(CSRF_SHAPE.fullmatch(sent)) and hmac.compare_digest(sent.encode(), _csrf_for(token).encode())


def _request_token() -> tuple[str | None, str]:
    """(token, how) where how is 'cookie' or 'bearer'. The only place a session is read from."""
    token = request.cookies.get(_cookie_name())
    return (token, 'cookie') if token else (None, 'none')


def _set_session_cookie(response, token: str) -> None:
    response.set_cookie(_cookie_name(), token, max_age=SESSION_DAYS * 86400, path='/',
                        secure=_secure_cookie(), httponly=True, samesite='Lax')


def _clear_session_cookie(response) -> None:
    response.delete_cookie(_cookie_name(), path='/', secure=_secure_cookie(), httponly=True, samesite='Lax')


def _engine():
    return road_repository.get_engine()


def _load_session(conn, token: str):
    return conn.execute(text(
        'select s.user_id, s.expires_at, u.email, u.name, u.picture from user_sessions s '
        'join users u on u.id = s.user_id where s.token_hash = :h and s.expires_at > now()'),
        {'h': _digest('session', token)}).mappings().first()


def _new_session(conn, user_id) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute(text('delete from user_sessions where expires_at <= now()'))
    conn.execute(text('insert into user_sessions(token_hash, user_id, expires_at) '
                      "values (:h, :u, now() + make_interval(days => :d))"),
                 {'h': _digest('session', token), 'u': user_id, 'd': SESSION_DAYS})
    return token


def signed_in(view):
    """Require a live session; on writes also require a trusted Origin and the CSRF header."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        writing = request.method not in ('GET', 'HEAD', 'OPTIONS')
        if writing:
            _check_origin()
        token, how = _request_token()
        if not token:
            raise AccountsError(401, 'Sign in required')
        with _engine().begin() as conn:
            session = _load_session(conn, token)
            if session is None:
                raise AccountsError(401, 'Sign in required')
            if writing and how == 'cookie' and not _csrf_ok(token):
                raise AccountsError(403, 'CSRF check failed')
            refresh = session['expires_at'] - timedelta(days=SESSION_DAYS) + REFRESH_AFTER \
                < datetime.now(timezone.utc)
            if refresh:
                conn.execute(text('update user_sessions set expires_at = now() + make_interval(days => :d) '
                                  'where token_hash = :h'), {'d': SESSION_DAYS, 'h': _digest('session', token)})
        g.session_token, g.user_id, g.user = token, session['user_id'], session
        response = make_response(view(*args, **kwargs))
        if refresh and how == 'cookie' and request.cookies.get(_cookie_name()) and \
                not response.headers.get('Set-Cookie'):
            _set_session_cookie(response, token)
        return response
    return wrapper


def _user_json(row) -> dict:
    return {'email': row['email'], 'name': row['name'], 'picture': row['picture']}


# --- sign in / out ----------------------------------------------------------------------------

def _sign_in(credential) -> tuple[str, dict]:
    try:
        claims = _verifier()(credential)
    except InvalidGoogleToken as error:
        LOGGER.info('google sign-in rejected: %s', error.reason)
        if error.reason == 'certs-unavailable':
            raise AccountsError(503, 'Google sign-in is temporarily unavailable')
        raise AccountsError(401, 'Google sign-in failed')
    with _engine().begin() as conn:
        user = conn.execute(text(
            'insert into users(google_sub, email, name, picture) values (:sub, :email, :name, :picture) '
            'on conflict (google_sub) do update set email = excluded.email, name = excluded.name, '
            'picture = excluded.picture, last_login_at = now() '
            'returning id, email, name, picture'),
            {'sub': claims['sub'], 'email': claims['email'][:MAX_TEXT],
             'name': (claims.get('name') or None) and claims['name'][:MAX_TEXT],
             'picture': (claims.get('picture') or None) and claims['picture'][:1000]}).mappings().one()
        token = _new_session(conn, user['id'])
    LOGGER.info('google sign-in ok')
    return token, _user_json(user)


@api.route('/api/auth/google', methods=['POST'])
def sign_in_with_google():
    """Pop-up mode: the app posts GIS's credential as JSON."""
    _check_origin()
    _secret()
    body = request.get_json(silent=True)
    if not request.is_json or not isinstance(body, dict):
        raise AccountsError(400, 'Expected a JSON body with a credential')
    token, user = _sign_in(body.get('credential'))
    response = jsonify({'user': user, 'csrf_token': _csrf_for(token)})
    _set_session_cookie(response, token)
    return response


@api.route('/api/auth/google/redirect', methods=['POST'])
def sign_in_with_google_redirect():
    """Redirect mode (GIS ux_mode=redirect, login_uri): a cross-site form POST from Google.
    Protected by Google's double-submit cookie: the g_csrf_token cookie must equal the form field."""
    _secret()
    cookie, field = request.cookies.get('g_csrf_token', ''), request.form.get('g_csrf_token', '')
    # Compare bytes: compare_digest raises on non-ASCII str, which would be a 500, not a 403.
    if not cookie or not hmac.compare_digest(cookie.encode(), field.encode()):
        raise AccountsError(403, 'CSRF check failed')
    try:
        token, _ = _sign_in(request.form.get('credential'))
    except AccountsError as error:
        if error.status == 401:
            return redirect('/?signin=failed', code=303)
        raise
    response = redirect('/?signin=ok', code=303)
    _set_session_cookie(response, token)
    return response


@api.route('/api/auth/logout', methods=['POST'])
def sign_out():
    """Idempotent: with no live session it just clears the cookie."""
    _check_origin()
    token, how = _request_token()
    if token:
        with _engine().begin() as conn:
            if _load_session(conn, token) is not None:
                if how == 'cookie' and not _csrf_ok(token):
                    raise AccountsError(403, 'CSRF check failed')
                conn.execute(text('delete from user_sessions where token_hash = :h'), {'h': _digest('session', token)})
    response = make_response('', 204)
    _clear_session_cookie(response)
    return response


# --- me ---------------------------------------------------------------------------------------

@api.route('/api/me', methods=['GET'])
@signed_in
def me():
    with _engine().connect() as conn:
        count = conn.execute(text('select count(*) from saved_roads where user_id = :u'), {'u': g.user_id}).scalar_one()
    return jsonify({'user': _user_json(g.user), 'saved_count': count, 'csrf_token': _csrf_for(g.session_token)})


@api.route('/api/me', methods=['DELETE'])
@signed_in
def delete_me():
    """Deletes the user; saved roads and every session go with it (on delete cascade).
    Revoking the Google grant is the app's job (google.accounts.id.revoke): an ID-token sign-in
    gives the server no Google access token to revoke with."""
    with _engine().begin() as conn:
        conn.execute(text('delete from users where id = :u'), {'u': g.user_id})
    LOGGER.info('account deleted')
    response = make_response('', 204)
    _clear_session_cookie(response)
    return response


# --- saved roads ------------------------------------------------------------------------------

def _road_id(value) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= ROAD_ID_MAX or not value.isprintable():
        raise AccountsError(400, 'Invalid road id')
    return value


def _optional_text(value, name):
    if value is None:
        return None
    if not isinstance(value, str):
        raise AccountsError(400, f'Invalid {name}')
    return value[:MAX_TEXT]


def _center(value):
    if value is None:
        return None
    if (not isinstance(value, list) or len(value) != 2 or
            not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value)
            or not (-180 <= value[0] <= 180 and -90 <= value[1] <= 90)):
        raise AccountsError(400, 'Invalid center')
    return [float(v) for v in value]


def _saved_at(value):
    """Client time for a device save; never in the future, so a bad clock can't pin a road on top."""
    now = datetime.now(timezone.utc)
    if value is None:
        return now
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00')) if isinstance(value, str) else None
    except ValueError:
        parsed = None
    if parsed is None:
        raise AccountsError(400, 'Invalid saved_at')
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return min(parsed, now)


def _road_json(row) -> dict:
    return {'id': row['road_id'], 'name': row['name'], 'subtitle': row['subtitle'],
            'center': list(row['center']) if row['center'] is not None else None,
            'saved_at': row['saved_at'].astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')}


SAVED_COLUMNS = 'road_id, name, subtitle, center, saved_at'


def _list_saved(conn) -> list[dict]:
    return [_road_json(r) for r in conn.execute(text(
        f'select {SAVED_COLUMNS} from saved_roads where user_id = :u order by saved_at desc, road_id'),
        {'u': g.user_id}).mappings()]


@api.route('/api/me/saved', methods=['GET'])
@signed_in
def list_saved():
    with _engine().connect() as conn:
        return jsonify({'roads': _list_saved(conn)})


@api.route('/api/me/saved/<path:road_id>', methods=['PUT'])
@signed_in
def save_road(road_id):
    """Idempotent. A road saved again keeps its first saved_at; its name, subtitle and center are
    refreshed."""
    road_id = _road_id(road_id)
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        raise AccountsError(400, 'Expected a JSON object')
    with _engine().begin() as conn:
        row = conn.execute(text(
            'insert into saved_roads(user_id, road_id, name, subtitle, center) values (:u, :r, :n, :s, :c) '
            'on conflict (user_id, road_id) do update set name = coalesce(excluded.name, saved_roads.name), '
            'subtitle = coalesce(excluded.subtitle, saved_roads.subtitle), '
            'center = coalesce(excluded.center, saved_roads.center) '
            f'returning {SAVED_COLUMNS}, (xmax = 0) as created'),
            {'u': g.user_id, 'r': road_id, 'n': _optional_text(body.get('name'), 'name'),
             's': _optional_text(body.get('subtitle'), 'subtitle'), 'c': _center(body.get('center'))}).mappings().one()
    return jsonify({'road': _road_json(row)}), 201 if row['created'] else 200


@api.route('/api/me/saved/<path:road_id>', methods=['DELETE'])
@signed_in
def unsave_road(road_id):
    """Idempotent: removing a road that isn't saved is still 204."""
    with _engine().begin() as conn:
        conn.execute(text('delete from saved_roads where user_id = :u and road_id = :r'),
                     {'u': g.user_id, 'r': _road_id(road_id)})
    return '', 204


@api.route('/api/me/saved:merge', methods=['POST'])
@signed_in
def merge_saved():
    """First sign-in on a device: add the device's saves to the account as a union. A road already
    in the account keeps the earlier of the two saved dates. Idempotent, so a retried merge after
    a lost response changes nothing. Returns how many roads were new and the full list."""
    body = request.get_json(silent=True)
    roads = body.get('roads') if isinstance(body, dict) else None
    if not isinstance(roads, list) or len(roads) > MAX_MERGE:
        raise AccountsError(400, f'Expected {{"roads": [...]}} with at most {MAX_MERGE} roads')
    rows = {}
    for item in roads:
        if not isinstance(item, dict):
            raise AccountsError(400, 'Invalid road')
        road_id = _road_id(item.get('id'))
        row = {'u': g.user_id, 'r': road_id, 'n': _optional_text(item.get('name'), 'name'),
               's': _optional_text(item.get('subtitle'), 'subtitle'), 'c': _center(item.get('center')),
               't': _saved_at(item.get('saved_at'))}
        if road_id not in rows or row['t'] < rows[road_id]['t']:
            rows[road_id] = row
    added = 0
    with _engine().begin() as conn:
        for row in rows.values():
            added += conn.execute(text(
                'insert into saved_roads(user_id, road_id, name, subtitle, center, saved_at) '
                'values (:u, :r, :n, :s, :c, :t) on conflict (user_id, road_id) do update set '
                'saved_at = least(saved_roads.saved_at, excluded.saved_at), '
                'name = coalesce(saved_roads.name, excluded.name), '
                'subtitle = coalesce(saved_roads.subtitle, excluded.subtitle), '
                'center = coalesce(saved_roads.center, excluded.center) '
                'returning (xmax = 0) as created'), row).scalar_one()
        saved = _list_saved(conn)
    return jsonify({'added': added, 'roads': saved})
