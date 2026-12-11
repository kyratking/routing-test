"""The three outside services. The only module that does network I/O."""
import functools
import hashlib
import json
import re
from datetime import UTC, datetime
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.core.cache import cache

from .core import H, decode_flexpolyline, decode_polyline

TIMEOUT_S = 20
CACHE_S = 600
TARE_LB = 35000  # empty tractor-trailer; routers restrict roads by gross weight, the API takes cargo weight
LB_PER_KG = 2.20462
VALHALLA_TOO_FAR = 154
VALHALLA_FERRY_ENTER = 28  # maneuver type whose time is the crossing
FORECAST_DAYS = 16  # Open-Meteo rejects a request that ends past today (UTC) plus this many days
LATLON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class ProviderError(Exception):
    pass


class BadInput(Exception):
    """The request names a place or a key the providers reject; the user can fix it."""


def _boundary(fn):
    """Turn network errors and unexpected payloads into ProviderError."""
    @functools.wraps(fn)
    def wrapped(*args):
        try:
            return fn(*args)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
            raise ProviderError(f"{fn.__name__}: {e}") from e
    return wrapped


def _get_json(url):
    key = "provider:" + hashlib.sha256(url.encode()).hexdigest()
    data = cache.get(key)
    if data is None:
        with urlopen(Request(url, headers={"User-Agent": "route-weather-dev"}), timeout=TIMEOUT_S) as resp:
            data = json.load(resp)
        cache.set(key, data, CACHE_S)
    return data


@_boundary
def geocode(text):
    m = LATLON.match(text)
    if m and abs(float(m[1])) <= 90 and abs(float(m[2])) <= 180:
        return {"label": text, "lat": float(m[1]), "lon": float(m[2])}
    hits = _get_json(f"https://nominatim.openstreetmap.org/search?q={quote(text)}&format=jsonv2&limit=1")
    if not hits:
        raise BadInput(f"Could not find a place called {text!r}.")
    return {"label": hits[0]["display_name"], "lat": float(hits[0]["lat"]), "lon": float(hits[0]["lon"])}


@_boundary
def get_routes(origin, destination, load_lb, depart, here_key):
    """Return [{geometry: [[lon, lat], ...], distance_mi, stretches, profile}] in router order.

    stretches is [(first geometry index, seconds, is_ferry), ...] in route order; each runs to the next one's
    index, the last to the end of the geometry.
    """
    gross_kg = (TARE_LB + load_lb) / LB_PER_KG
    if here_key:
        return _here_routes(origin, destination, gross_kg, depart, here_key)
    try:
        return _valhalla_routes(origin, destination, gross_kg)
    except HTTPError as e:
        error = json.load(e)
        if error.get("error_code") != VALHALLA_TOO_FAR:
            raise ProviderError(f"router: {error.get('error', e)}") from None
    return _osrm_routes(origin, destination)


def _valhalla_routes(origin, destination, gross_kg):
    data = _get_json("https://valhalla1.openstreetmap.de/route?json=" + quote(json.dumps({
        "locations": [{"lat": origin["lat"], "lon": origin["lon"]},
                      {"lat": destination["lat"], "lon": destination["lon"]}],
        "costing": "truck", "costing_options": {"truck": {"weight": round(gross_kg / 1000, 2)}},
        "alternates": 2, "units": "miles"})))
    routes = []
    for trip in [data["trip"], *(a["trip"] for a in data.get("alternates", []))]:
        leg = trip["legs"][0]
        routes.append({"geometry": decode_polyline(leg["shape"], 6), "distance_mi": round(trip["summary"]["length"], 1),
                       "stretches": [(m["begin_shape_index"], m["time"], m["type"] == VALHALLA_FERRY_ENTER)
                                     for m in leg["maneuvers"]],
                       "profile": "truck"})
    return routes


def _osrm_routes(origin, destination):
    coords = f"{origin['lon']},{origin['lat']};{destination['lon']},{destination['lat']}"
    data = _get_json(f"https://router.project-osrm.org/route/v1/driving/{coords}"
                     "?alternatives=3&overview=full&geometries=geojson&annotations=duration")
    if data.get("code") != "Ok":
        raise ProviderError(f"router: {data.get('code')} {data.get('message', '')}".strip())
    routes = []
    for r in data["routes"][:3]:
        routes.append({"geometry": r["geometry"]["coordinates"], "distance_mi": round(r["distance"] / 1609.344, 1),
                       "stretches": [(i, d, False) for i, d in enumerate(r["legs"][0]["annotation"]["duration"])],
                       "profile": "car"})
    return routes


def _here_routes(origin, destination, gross_kg, depart, here_key):
    url = "https://router.hereapi.com/v8/routes?" + urlencode({
        "transportMode": "truck", "alternatives": 2, "return": "polyline,summary",
        "spans": "duration,speedLimit", "vehicle[grossWeight]": round(gross_kg),
        "departureTime": depart.isoformat(timespec="seconds"),
        "origin": f"{origin['lat']},{origin['lon']}", "destination": f"{destination['lat']},{destination['lon']}",
        "apiKey": here_key})
    try:
        data = _get_json(url)
    except HTTPError as e:
        if e.code in (401, 403):
            raise BadInput("HERE rejected the API key.") from None
        raise
    routes = []
    for r in data["routes"][:3]:
        geometry, stretches = [], []
        for sec in r["sections"]:  # a route has several sections when it uses a ferry
            base, is_ferry = len(geometry), sec["transport"]["mode"] == "ferry"
            geometry += decode_flexpolyline(sec["polyline"])
            # span offsets index this section's polyline
            stretches += [(base + span["offset"], span["duration"], is_ferry) for span in sec["spans"]]
        routes.append({"geometry": geometry, "stretches": stretches, "profile": "truck",
                       "distance_mi": round(sum(s["summary"]["length"] for s in r["sections"]) / 1609.344, 1)})
    if not routes:
        raise ProviderError("HERE found no truck route between these places.")
    return routes


@_boundary
def get_weather(points, start_ts, n_hours):
    """Per (lat, lon) point, n_hours hourly (wind_mph, rain_in_hr, snow_in_hr) from start_ts; None = unknown."""
    keys = [(round(lat, 3), round(lon, 3)) for lat, lon in points]
    unique = list(dict.fromkeys(keys))
    hours = [start_ts + i * H for i in range(n_hours)]
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    end = min(hours[-1], today + FORECAST_DAYS * 24 * H - H)
    fmt = "%Y-%m-%dT%H:00"
    found = {}
    for i in range(0, len(unique), 100):
        batch = unique[i:i + 100]
        data = _get_json("https://api.open-meteo.com/v1/forecast?" + urlencode({
            "latitude": ",".join(str(lat) for lat, _ in batch),
            "longitude": ",".join(str(lon) for _, lon in batch),
            "hourly": "wind_gusts_10m,rain,showers,snowfall",
            "wind_speed_unit": "mph", "precipitation_unit": "inch", "timeformat": "unixtime",
            "start_hour": datetime.fromtimestamp(hours[0], UTC).strftime(fmt),
            "end_hour": datetime.fromtimestamp(end, UTC).strftime(fmt),
        }))
        for key, loc in zip(batch, data if isinstance(data, list) else [data], strict=True):
            h = loc["hourly"]
            by_time = {t: (w, None if r is None or s is None else round(r + s, 3), sn)
                       for t, w, r, s, sn in zip(h["time"], h["wind_gusts_10m"], h["rain"], h["showers"], h["snowfall"])}
            found[key] = [by_time.get(t, (None, None, None)) for t in hours]
    return [found[k] for k in keys]
