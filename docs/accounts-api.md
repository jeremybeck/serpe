# Accounts API (accounts-v1, slice A03)

Google sign-in, a server session, and each user's saved roads. Built ahead of the app UI (slice 04) and the
Google Client ID (INT-87). The code is in `backend/api/accounts.py`, `backend/core/google_identity.py` and
`backend/migrations/012_accounts.sql`.

## Same origin

Only the account calls (`/api/auth/*`, `/api/me`, `/api/me/*`) go through the app's own origin. The app
(slice 04) sends them to `VITE_ACCOUNT_API_URL=/api`. On Render the static site rewrites just those three
paths to `https://serpe-api.onrender.com` (`render.yaml`). That makes the session cookie first-party.
`serpe.onrender.com` and `serpe-api.onrender.com` are different sites to a browser, so Safari would block
the cookie otherwise.

Browse needs no cookie, so it keeps calling serpe-api directly (`VITE_API_URL`), and map traffic never
goes through the proxy. Locally, Vite proxies all of `/api` to `localhost:5050`.

Render's rewrite docs say `*` "matches any string that appears starting at that position", so `/api/me/*`
covers nested ids and `saved:merge`. Rules apply first-match from the top, which is why they sit above
the `/*` SPA rule. The docs don't say whether `/api/me/*` matches `/api/me`, so that path has its own
rule. Query strings aren't documented either, and no account endpoint uses one.

## Endpoints

All responses are JSON with `Cache-Control: no-store`. Errors look like `{"error": "…"}`.

| Method and path | Needs | Returns |
|---|---|---|
| `POST /api/auth/google` `{"credential": "<GIS ID token>"}` | trusted Origin | `200 {"user": {email, name, picture}, "csrf_token"}` + session cookie. `401` bad token, `503` not configured or Google's keys unreachable |
| `POST /api/auth/google/redirect` (form: `credential`, `g_csrf_token`) | Google's `g_csrf_token` cookie = field | `303 /?signin=ok` + cookie, or `303 /?signin=failed`. For GIS `ux_mode: "redirect"` with `login_uri` = `https://serpe.onrender.com/api/auth/google/redirect` |
| `POST /api/auth/logout` | CSRF (if signed in) | `204`, cookie cleared; idempotent |
| `GET /api/me` | session | `{"user", "saved_count", "csrf_token"}` or `401` |
| `DELETE /api/me` | session + CSRF | `204`; deletes the user, their saved roads and all their sessions |
| `GET /api/me/saved` | session | `{"roads": [{id, name, subtitle, center, saved_at}]}`, newest first |
| `PUT /api/me/saved/<id>` `{name?, subtitle?, center?}` | session + CSRF | `201` new or `200` existing `{"road"}`; a re-save keeps the first `saved_at` |
| `DELETE /api/me/saved/<id>` | session + CSRF | `204`; idempotent |
| `POST /api/me/saved:merge` `{"roads": [device saves]}` | session + CSRF | `{"added", "roads"}`. Union; a road in both keeps the earlier `saved_at`; idempotent, so a lost response can be retried. At most 1000 roads; future dates are clamped to now |

Road objects use the device list's shape (`serpe.savedRoads.v1`: `id`, `name`, `subtitle`, `center`,
`saved_at`), so the device list can be posted to merge as it is. Unknown keys such as `path` are ignored.

**CSRF.** Send `X-CSRF-Token: <csrf_token>` on every POST, PUT and DELETE after sign-in. Take the token from
the sign-in response or from `GET /api/me` after a reload. Writes whose `Origin` isn't the app's
(`SERPE_CORS_ORIGINS` or the request's own host) are refused.

**Session.** The cookie is `__Host-serpe_session`: httpOnly, Secure, SameSite=Lax, Path=/, no Domain. It
lasts 90 days from last use and is refreshed at most once a day. The database stores only an HMAC of the
token. Sign-out and account deletion end the session immediately.

**Deleting the account and the Google grant.** The server deletes the data. Revoking the Google grant is the
app's job (`google.accounts.id.revoke(email)`), because an ID-token sign-in gives the server no Google access
token to revoke with.

**Logs.** Logs never include the token, the credential, the email, the name or the Google id. Sign-in logs
only `google sign-in ok` or `google sign-in rejected: <reason>`.

## Configuration (serpe-api)

| Variable | Notes |
|---|---|
| `GOOGLE_CLIENT_ID` | The Web client ID (INT-87). `sync: false`; set in the Render dashboard |
| `SESSION_SECRET` | 32+ random characters. `sync: false`. Changing it signs everyone out |
| `SERPE_CORS_ORIGINS` | Already `https://serpe.onrender.com`; also used as the trusted Origin list |
| `SERPE_COOKIE_SECURE` | Default `true`. Set `false` only for plain-http local development |

Until both secrets are set, the sign-in endpoints answer `503` and everything else is unaffected.

## Local check

`backend/dev/accounts_dev_server.py` runs the real API with a test page at `/api/dev/signin-check`.

- `--mock` signs tokens with a local key; it's used by `frontend/scripts/accounts-proxy-proof.mjs`.
- `--live` uses Google's real verifier and button.

Serve the app over https, or set `SERPE_COOKIE_SECURE=false`. WebKit, like Safari, refuses Secure cookies
on plain `http://localhost`.

**Live test (INT-87), once the owner has the Client ID:**

1. In Google Cloud, add `http://localhost:3000` to the client's Authorized JavaScript origins.
2. Run the API against a migrated local database:
   `GOOGLE_CLIENT_ID=<id> SESSION_SECRET=<random> DATABASE_URL=<local> python backend/dev/accounts_dev_server.py --live`.
3. In another terminal: `cd frontend && npm run dev`.
4. Open `http://localhost:3000/api/dev/signin-check` in Chrome and sign in with Google.
5. Expect the following, then click **Sign out** and expect `401` afterwards:
   - `POST /api/auth/google: 200`;
   - `session cookie visible to JS: false`;
   - after **Run account checks**: `PUT saved: 201`, `merge: 1`, `PUT without CSRF: 403`.

## On Render, after the first deploy (not provable locally)

Render's docs confirm that static-site rewrites forward the request's `Cookie` and `Authorization` headers.
They don't say whether the response's `Set-Cookie` is passed back. Check on the live site:

1. `curl -si -X POST https://serpe.onrender.com/api/auth/google -H 'Content-Type: application/json' -H 'Origin: https://serpe.onrender.com' -d '{"credential":"x"}'`
   returns `401 {"error":"Google sign-in failed"}` from the API (or `503` before the secrets are set). This
   proves POSTs, bodies and Origin reach the API through the rewrite.
2. `curl -si https://serpe.onrender.com/api/me` returns `401 {"error":"Sign in required"}`, and so does
   `/api/me/saved`. Both prove the exact and wildcard `/api/me` rules reach the API. Browse is unaffected:
   it still calls serpe-api directly.
3. With the real Client ID (slice 05), sign in on the live site. DevTools should show `__Host-serpe_session`
   on `serpe.onrender.com`, and `GET /api/me` should return `200`.

If step 3 shows Render dropping `Set-Cookie`, use the **bearer fallback**:
- return the session token in the sign-in response body;
- have `_request_token()` in `backend/api/accounts.py` also read `Authorization: Bearer <token>` (no CSRF
  header is needed for a bearer token);
- have the app keep the token in memory or storage and send the header.

The rest of the API is unchanged.
