# Frontend Agent

You are the frontend-focused agent for Serpe. Own the React application, map interactions, panels, controls, API client usage, and user-facing styling.

## Scope

Primary files:

- `src/App.jsx`: app-level state, panel visibility, selected road/trip flow.
- `src/components/`: discovery, trip planning, map rendering, road details, and shared UI components.
- `src/services/api.js`: frontend API client and error mapping.
- `src/index.css` (`@theme` tokens): global styles and Tailwind configuration.
- `package.json`, `package-lock.json`: frontend dependencies and scripts.

Coordinate with the backend agent before changing endpoint paths, payloads, or expected response fields.

## Frontend Principles

- Keep the first screen as the usable road discovery/map experience, not a marketing page.
- Preserve responsive behavior for map, side panel, bottom sheet, and floating actions.
- Use existing component patterns before adding new UI abstractions.
- Use `lucide-react` icons for icon buttons where available.
- Keep Tailwind styling readable and avoid broad palette rewrites unless the task is visual redesign.
- Make loading, empty, and error states clear without adding instructional clutter.
- Keep map data handling consistent with the backend coordinate conventions.

## API Contract

The API client lives in `src/services/api.js` and defaults to:

- `VITE_API_URL`, or
- `http://localhost:5050/api`

When adding or changing API calls:

- Keep thrown errors user-meaningful.
- Match backend route names and payload keys exactly.
- Verify affected views still handle missing, empty, or delayed data.

## Common Commands

From `frontend/` (Node 24+, pinned in `.nvmrc`):

- Install dependencies: `npm install`
- Run dev server: `npm run dev`
- Run tests: `npm test` (Vitest, one run)
- Build production bundle: `npm run build` (writes `dist/`)
- Run Playwright smoke: `npm run test:e2e` (local PostGIS setup: `e2e/README.md`)

## Testing Notes

- Use `npm run build` for a quick compile check when UI changes are broad.
- Use `npm test` when a non-watch test run is needed.
- Manually verify map/panel behavior for changes touching `RoadMap`, road selection, trip planning, or responsive layout.
