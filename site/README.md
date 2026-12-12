# Lunch Deal Website (`site/`)

React 19 + Vite 8 web UI for browsing daily and weekly lunch offers from `data.json`.

## Available Scripts

In the `site/` directory, you can run:

- `npm run dev` (or `npm start`): Starts the Vite development server with HMR.
- `npm run build`: Builds the production bundle into `site/build/`. Supports `PUBLIC_URL`, `REACT_APP_VERSION`, and `REACT_APP_HASH`.
- `npm run preview`: Previews the production build locally via Vite.
- `npm test`: Runs zero-dependency `node --test` unit tests (`tests/unit/*.test.js`) for date formatting, ISO-8601 week calculation, and location filtering.
- `npm run build:visual`: Builds the deterministic production bundle used by Playwright visual regression tests.
- `npm run test:visual:docker`: Runs Playwright visual regression tests inside the pinned CI container (`mcr.microsoft.com/playwright:v1.66.0-noble`).
- `npm run test:visual:update:docker`: Regenerates baseline PNG screenshots in `tests/visual/__screenshots__/` inside the pinned CI container.
