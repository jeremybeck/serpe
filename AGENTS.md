# Serpe Agent Guide

Serpe is a road discovery application with a Flask/Python backend and a React/Tailwind frontend. Use the most specific `AGENTS.md` for the files you are editing:

- Backend work: see `backend/AGENTS.md`.
- Frontend work: see `frontend/AGENTS.md`.
- Shared docs, scripts, or repo-wide changes: follow this file.

## Repository Map

- `backend/`: Flask API, road discovery algorithms, routing, caching, and tests.
- `frontend/`: React app, map UI, panels, controls, Tailwind styles, and API client.
- `archived/`: old or experimental code. Do not use as the source of truth unless the user explicitly asks.
- `exploration/`: notebooks and scripts for research or migration experiments.
- `start.sh`: starts the full local app.

## Shared Practices

- Prefer small, scoped changes that follow the existing file organization.
- Preserve API contracts between `backend/api/main.py` and `frontend/src/services/api.js`.
- Keep secrets out of the repo. Use `secrets.toml.example` and `SECRETS.md` as references only.
- Avoid changing generated dependency lockfiles unless dependency changes require it.
- Treat untracked or modified files as user work unless you created them in the current task.

## Running The App

- Full app: `./start.sh`
- Backend only: `cd backend && python api/main.py`
- Frontend only: `cd frontend && npm start`

Default local URLs:

- Frontend: `http://localhost:3000`
- Backend API: `http://localhost:5050`

## Verification

Run the smallest useful check for the change:

- Backend logic/API changes: run targeted backend tests or a focused API script.
- Frontend changes: run `npm test` or `npm run build` from `frontend/` when practical.
- Cross-stack changes: verify both the API shape and the UI caller.

If a check depends on local OSM/network data, document what was and was not verified.
