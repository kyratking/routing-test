# Truck Weather Router

A React + Django web app that helps a truck driver pick the safest route. It gets up to three routes between two places, checks the forecast where the truck will be at each point along the way, scores the weather risk with the rules below, and recommends a route.

Live: https://truck-weather-router.fly.dev

## What it does

1. The driver enters an origin, a destination, a departure time, the load weight and a checkpoint interval (10, 25 or 50 miles). A HERE API key is optional; see [Routing](#routing).
2. The backend geocodes both places and asks a truck router for up to three routes.
3. Along each route it places a checkpoint every interval and one at the destination, and works out the truck's ETA at each one.
4. It looks up the hourly forecast for that checkpoint at that ETA and scores the risk.
5. It ranks the routes and recommends the best one.
6. The map shows every route coloured by risk, the checkpoints with their ETA and weather, a summary card per route, and a risk heatmap around the trip with a 0 to 48 hour slider.

## Rules

### Weather risk at a checkpoint

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind gust (mph) | < 25 | 25 to < 35 | 35 to < 45 | 45 to < 55 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10 to < 0.25 | 0.25 to < 0.50 | 0.50 to 1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5 to < 1.0 | 1.0 to < 2.0 | 2.0 to 3.0 | > 3.0 |

- The brief's ranges share their edges (0.25 is in both Moderate and High). Here each range includes its lower bound. The No Travel bounds follow the brief exactly: wind is No Travel at 55 mph, rain and snow only above 1.00 and 3.0.
- Wind uses gust speed, which is the more cautious reading for a high-sided vehicle. Rain is rain plus showers.
- The checkpoint's risk is the worst of the three, and its cause is the condition that set it. Ties go to wind, then rain, then snow.
- If any of the three values is missing, the checkpoint's risk is unknown.

### Load weight

- Wind ≥ 55 mph is No Travel for any load.
- Wind 45 to 54 mph with a load over 30,000 lb is No Travel.
- Wind 35 to 44 mph with a load over 40,000 lb is Severe.

### Segments

A segment runs between two neighbouring checkpoints and takes the worse risk of its two ends. If either end is unknown, the segment is unknown.

### Recommendation

Routes are ranked by, in order:

1. Fewest No Travel miles
2. Fewest Severe miles
3. Fewest High miles
4. Lowest average risk (over miles with a known risk, rounded to one decimal)
5. Shortest travel time

The top route is recommended. If it still has No Travel miles, the app warns the driver not to travel at that departure time.

### ETAs

- Drive time comes from the router's own time for each stretch of road, so slow city miles and fast highway miles are not averaged.
- A 10-hour break follows every full 11 hours of driving.
- Ferry crossings add their time to the ETA but do not count as driving hours.

### Forecast

- Weather comes from Open-Meteo's hourly forecast at each checkpoint's ETA hour. A checkpoint past the end of Open-Meteo's forecast (about 16 days) is unknown.
- The heatmap covers grid cells within 30 miles of any route, on a 0.25° grid that doubles in size until there are at most 300 cells. It has 49 hourly frames starting at the departure hour, scored with the same rules and load.

## Routing

| HERE key entered | Route source |
|---|---|
| Yes | HERE truck routing, with the truck's gross weight and the departure time (for traffic) |
| No | Valhalla's free truck profile (FOSSGIS public server) |
| No, and the trip is over 1,500 km | OSRM's car profile, with a warning, because the free Valhalla server refuses longer trips |

The gross weight sent to the truck routers is 35,000 lb (an empty tractor-trailer) plus the load.

The HERE key is typed into the form, saved in the browser's `localStorage`, and sent with each request in the `X-Here-Api-Key` header. The server stores no key and never logs it, so nobody can run up HERE charges on the deployment without a key of their own.

Geocoding uses Nominatim (OpenStreetMap). Coordinates such as `39.74,-104.99` are accepted as places too.

## Repository layout

```
backend/            Django API
  planner/core.py       rules: risk, ETAs, checkpoints, ranking, heatmap grid (no network I/O)
  planner/providers.py  geocoding, routing and weather clients
  planner/views.py      POST /api/plan: input validation and errors
  planner/tests.py      unit tests for the rules
  settings.py           settings, read from environment variables
frontend/           React + TypeScript + MapLibre, built with Vite
  fixture.json          sample API response for working on the UI without the backend
Dockerfile          production image: builds the frontend, serves it and the API from Django
fly.toml            Fly.io app config
```

## Prerequisites

- Python 3.12 or newer (developed on 3.14)
- Node.js 20.19+ or 22.12+, with npm (developed on Node 24)
- Optional: Docker, to build and run the production image
- Optional: [flyctl](https://fly.io/docs/flyctl/install/), to deploy

## Environment variables

None are needed for local development.

| Variable | Default | Purpose |
|---|---|---|
| `DEBUG` | `1` | `0` in production. The Docker image sets `0`. |
| `SECRET_KEY` | a dev-only value when `DEBUG=1` | Required when `DEBUG=0`. Use a long random string. |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated host names the server answers to. |

## Run locally (development)

Backend, on port 8000:

```sh
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py test
.venv/bin/python manage.py runserver 8000
```

Frontend, in a second terminal:

```sh
cd frontend
npm ci
npm run dev        # http://localhost:5173, proxies /api to the backend on port 8000
```

To work on the UI without the backend, run `npm run fixture` instead. It answers `/api/plan` with `frontend/fixture.json`.

## Production build

The production build is one Docker image. Django serves the built frontend at `/` and the API at `/api/plan` on the same port, through gunicorn.

```sh
docker build -t truck-weather-router .
docker run -p 8000:8000 \
  -e SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')" \
  truck-weather-router
```

Open http://localhost:8000. On another host name, also pass `-e ALLOWED_HOSTS=<host>`.

Without Docker, after the development setup above:

```sh
(cd frontend && npm run build)
cd backend
DEBUG=0 SECRET_KEY=<long random string> .venv/bin/gunicorn wsgi --bind 0.0.0.0:8000 --workers 2 --threads 4 --timeout 120
```

## Deploy to Fly.io

`fly.toml` deploys the app `truck-weather-router` to the `iad` region with one machine that stays running. For your own copy, change `app` and `ALLOWED_HOSTS` in `fly.toml` to your app's name, then:

```sh
fly apps create <app-name>
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(50))" | fly secrets import --stage
fly deploy --remote-only --ha=false
```

`--remote-only` builds the image on Fly's builders, so Docker is not needed locally. Later deploys need only `fly deploy --remote-only`.

## API

`POST /api/plan` with a JSON body:

```json
{"origin": "Denver, CO", "destination": "Kansas City, MO", "depart_at": "2026-12-12T08:00:00-07:00", "load_lb": 42000, "interval_mi": 25}
```

- `depart_at` needs a UTC offset and must be between 1 hour ago and 7 days ahead.
- `load_lb` is from 0 to 200,000. `interval_mi` is 10, 25 or 50.
- The optional `X-Here-Api-Key` header selects HERE routing.

The response has the routes (geometry, checkpoints, segments, summary, rank), `recommended_id`, `warnings` and the `heatmap`. `frontend/src/types.ts` is the full contract. Bad input returns 400 and a failed outside service returns 502, both as `{"error": "..."}`.

## Known limits

- Open-Meteo's free tier allows about 600 locations a minute. A long trip at a 10-mile interval sends over 1,000 locations, so it fails with a 502 until the limit resets. 25 and 50 miles are fine for most trips.
- Without a HERE key the free Valhalla server often returns only one or two routes, and trips over 1,500 km fall back to a car profile.
- The 35,000 lb empty weight is an assumption. Change `TARE_LB` in `backend/planner/providers.py` to match the fleet.
- Responses from the outside services are cached in memory for 10 minutes, per server process.
