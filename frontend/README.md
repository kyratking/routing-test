# Truck Weather Router, frontend

Vite + React + TypeScript + maplibre-gl. Talks to the Django backend through `POST /api/plan`. The dev server proxies `/api` to `http://127.0.0.1:8000`.

```sh
npm install
npm run dev       # http://localhost:5173, needs the backend on :8000
npm run fixture   # same UI, /api/plan answered from fixture.json, no backend needed
npm run build     # type-check and build to dist/
```

`fixture.json` follows the API contract. It has 2 routes from Denver to Kansas City with every risk level, one checkpoint with no forecast, and 21 heatmap cells.
