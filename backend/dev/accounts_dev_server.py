"""Local accounts check: the real API plus a bare test page, served through the app's Vite proxy.

    # terminal 1: the API on :5050 (Vite proxies /api there), against a local, migrated database
    DATABASE_URL=postgresql://…/serpe SESSION_SECRET=$(python -c "import secrets;print(secrets.token_urlsafe(48))") \
      python backend/dev/accounts_dev_server.py --mock        # or --live, see below
    # terminal 2: the app's dev server
    cd frontend && npm run dev
    # browser: http://localhost:3000/api/dev/signin-check

--mock   Google is stood in for by a local signing key (accounts_testkit.FakeGoogle). The page has a
         "Mock sign-in" button. Used by frontend/scripts/accounts-proxy-proof.mjs. Never use outside a laptop.
--live   LIVE TEST (INT-87): the real Google verifier with $GOOGLE_CLIENT_ID. The page renders
         Google's own "Sign in with Google" button. Needs the Client ID to list
         http://localhost:3000 under "Authorized JavaScript origins".

Serve the app over https or set SERPE_COOKIE_SECURE=false: WebKit (like Safari) refuses Secure
cookies on plain http://localhost; Chrome accepts them. See docs/accounts-api.md.

Either way the page signs in through /api/auth/google on the page's own origin, then shows
/api/me, saves and lists a road, merges, and signs out, printing each response and whether
the session cookie reached the page (it shouldn't: it's httpOnly).

This file is a development tool. It is not imported by the app and is not deployed as a route:
the /api/dev/* routes below exist only in this process.
"""
from __future__ import annotations

import argparse
import html
import os
import secrets
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from flask import jsonify, request  # noqa: E402

PAGE = '''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Serpe sign-in check</title>
<style>body{{font:15px system-ui;margin:20px;max-width:720px}}button{{font:inherit;margin:4px 4px 4px 0;padding:8px 12px}}
pre{{background:#f3f3f3;padding:10px;white-space:pre-wrap;word-break:break-all}}</style>
<h1>Serpe sign-in check ({mode})</h1>
<p>Origin: <code id="origin"></code>. Every request goes to <code>/api</code> on this origin.</p>
{button}
<p><button id="run" disabled>Run account checks</button> <button id="logout">Sign out</button></p>
<pre id="log"></pre>
<script>
const log = (label, value) => {{ document.getElementById('log').textContent += label + ': ' + JSON.stringify(value) + '\\n'; }};
document.getElementById('origin').textContent = location.origin;
let csrf = null;
async function call(method, path, body) {{
  const r = await fetch('/api' + path, {{ method, credentials: 'same-origin',
    headers: Object.assign({{ 'Content-Type': 'application/json' }}, csrf ? {{ 'X-CSRF-Token': csrf }} : {{}}),
    body: body === undefined ? undefined : JSON.stringify(body) }});
  const text = await r.text();
  return {{ status: r.status, body: text ? JSON.parse(text) : null }};
}}
async function signIn(credential) {{
  const r = await call('POST', '/auth/google', {{ credential }});
  log('POST /api/auth/google', {{ status: r.status, user: r.body && r.body.user }});
  csrf = r.body && r.body.csrf_token;
  log('session cookie visible to JS', document.cookie.includes('serpe_session'));
  document.getElementById('run').disabled = r.status !== 200;
  window.__signedIn = r.status === 200;
}}
window.handleCredential = response => signIn(response.credential);
document.getElementById('run').onclick = async () => {{
  const me = await call('GET', '/me'); log('GET /api/me', {{ status: me.status, saved_count: me.body && me.body.saved_count }});
  log('PUT saved', (await call('PUT', '/me/saved/check-road-1', {{ name: 'Check road', center: [-105.2, 39.7] }})).status);
  log('merge', (await call('POST', '/me/saved:merge', {{ roads: [{{ id: 'check-road-2', saved_at: '2026-01-01T00:00:00Z' }}] }})).body.added);
  const list = await call('GET', '/me/saved'); log('GET /api/me/saved', list.body.roads.map(r => r.id));
  log('PUT without CSRF', await fetch('/api/me/saved/x', {{ method: 'PUT', credentials: 'same-origin' }}).then(r => r.status));
  window.__checksDone = true;
}};
document.getElementById('logout').onclick = async () => {{
  log('POST /api/auth/logout', (await call('POST', '/auth/logout')).status);
  log('GET /api/me after sign-out', (await call('GET', '/me')).status);
  csrf = null; window.__signedOut = true;
}};
{script}
</script>'''

MOCK_BUTTON = '<p><button id="mock">Mock sign-in</button></p>'
MOCK_SCRIPT = '''document.getElementById('mock').onclick = async () => {
  const t = await fetch('/api/dev/mock-token').then(r => r.json()); await signIn(t.credential); };'''
LIVE_BUTTON = '''<script src="https://accounts.google.com/gsi/client" async></script>
<div id="g_id_onload" data-client_id="{client_id}" data-callback="handleCredential" data-auto_prompt="false"></div>
<div class="g_id_signin" data-type="standard" data-theme="outline" data-size="large" data-shape="pill"
  data-text="signin_with" data-logo_alignment="left"></div>'''


def main() -> None:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--mock', action='store_true')
    mode.add_argument('--live', action='store_true')
    parser.add_argument('--port', type=int, default=5050)
    args = parser.parse_args()
    # The page is served over http://localhost through Vite; browsers accept Secure cookies there.
    from api.main import app

    if args.mock:
        from accounts_testkit import FakeGoogle
        google = FakeGoogle()
        app.config['GOOGLE_TOKEN_VERIFIER'] = google.verifier()
        @app.route('/api/dev/mock-token')
        def mock_token():
            n = secrets.token_hex(4)  # a new mock account on every sign-in
            return jsonify({'credential': google.token(sub=f'mock-{n}', email=f'mock{n}@example.com', name=f'Mock {n}')})
        button, script = MOCK_BUTTON, MOCK_SCRIPT
    else:
        client_id = os.environ.get('GOOGLE_CLIENT_ID', '')
        if not client_id:
            sys.exit('--live needs GOOGLE_CLIENT_ID')
        button, script = LIVE_BUTTON.format(client_id=html.escape(client_id, quote=True)), ''

    @app.route('/api/dev/signin-check')
    def signin_check():
        return PAGE.format(mode='mock Google' if args.mock else 'live Google', button=button, script=script)

    app.run(host='127.0.0.1', port=args.port, debug=False)


if __name__ == '__main__':
    main()
