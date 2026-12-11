# Truck weather router backend

Django API that ranks up to three routes by weather risk and travel time, and returns a 48-hour corridor risk heatmap.

```sh
uv venv --python 3.15 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python manage.py test
.venv/bin/python manage.py runserver 8000
```

`POST /api/plan` takes JSON `{origin, destination, depart_at, load_lb, interval_mi}`. Rules live in `planner/core.py`, outside services in `planner/providers.py`.

Geocoding uses Nominatim, routing uses the FOSSGIS Valhalla server (truck profile), and weather uses Open-Meteo. All three are free and need no key. Responses are cached in memory for 10 minutes. The API sends no CORS headers, so a frontend on another port must proxy `/api` to port 8000.

## Routing

Put `HERE_API_KEY=<key>` in `backend/.env` to use HERE truck routing. Without it the app uses Valhalla's truck profile. Valhalla's public server refuses trips over 1500 km, so those trips use the OSRM demo router's car profile, and the response warns about it.

Both truck routers get a gross weight of 35,000 lb (an empty tractor-trailer) plus `load_lb`, so they avoid roads with lower weight limits. ETAs follow the router's own per-segment drive times.
