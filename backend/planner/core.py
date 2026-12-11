"""Pure planning logic: risk rules, ETAs, checkpoints, segments, ranking, heatmap grid."""
import math
from bisect import bisect_left, bisect_right
from datetime import UTC, datetime

H = 3600
WINDOW = 49
LEVELS = 5  # 0 low, 1 moderate, 2 high, 3 severe, 4 no travel
THRESHOLDS = {  # (bound, inclusive): level = boundaries crossed; the brief's No Travel is ">" for rain and snow
    "wind": [(25, True), (35, True), (45, True), (55, True)],
    "rain": [(0.1, True), (0.25, True), (0.5, True), (1.0, False)],
    "snow": [(0.5, True), (1, True), (2, True), (3, False)],
}
LOAD_OVERRIDES = {3: (30000, 4), 2: (40000, 3)}  # wind level: (load must exceed, new level)


def risk(wind, rain, snow, load_lb):
    """Return (level, cause), or (None, None) when any value is unknown."""
    values = {"wind": wind, "rain": rain, "snow": snow}
    if None in values.values():
        return None, None
    levels = {k: sum(v >= b if inclusive else v > b for b, inclusive in THRESHOLDS[k]) for k, v in values.items()}
    above, raised = LOAD_OVERRIDES.get(levels["wind"], (math.inf, 0))
    if load_lb > above:
        levels["wind"] = raised
    cause = max(levels, key=levels.get)  # first max wins, so ties go wind, rain, snow
    return levels[cause], cause if levels[cause] else None  # nothing caused a low reading


def elapsed_s(drive_s):
    """Drive time plus a 10h break per full 11h block completed strictly before this point."""
    return drive_s + 10 * H * max(0, math.ceil(drive_s / (11 * H)) - 1)


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def haversine_mi(a, b):
    (lon1, lat1), (lon2, lat2) = a, b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 3958.8 * math.asin(math.sqrt(h))


_FLEX = {c: i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")}


def decode_flexpolyline(text):
    """HERE flexible polyline -> [[lon, lat], ...]. Any third dimension (elevation) is dropped."""
    nums, value, shift = [], 0, 0
    for ch in text:
        v = _FLEX[ch]
        value |= (v & 31) << shift
        if v & 32:
            shift += 5
        else:
            nums.append(value)
            value = shift = 0
    header = nums[1]  # nums[0] is the format version
    scale, dims = 10 ** (header & 15), 3 if (header >> 4) & 7 else 2
    out, lat, lon = [], 0, 0
    for i in range(2, len(nums) - dims + 1, dims):
        lat += (nums[i] >> 1) ^ -(nums[i] & 1)  # zigzag-encoded deltas
        lon += (nums[i + 1] >> 1) ^ -(nums[i + 1] & 1)
        out.append([lon / scale, lat / scale])
    return out


def decode_polyline(text, precision):
    """Google encoded polyline (polyline5 or polyline6) -> [[lon, lat], ...]."""
    nums, value, shift = [], 0, 0
    for ch in text:
        v = ord(ch) - 63
        value |= (v & 31) << shift
        if v & 32:
            shift += 5
        else:
            nums.append((value >> 1) ^ -(value & 1))
            value = shift = 0
    out, lat, lon, scale = [], 0, 0, 10 ** precision
    for dlat, dlon in zip(nums[::2], nums[1::2]):
        lat, lon = lat + dlat, lon + dlon
        out.append([lon / scale, lat / scale])
    return out


def _interp(x, xs, ys):
    """Piecewise-linear y at x over ascending xs that start at or below x; ys[-1] past the end."""
    i = bisect_right(xs, x)
    if i == len(xs):
        return ys[-1]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1])


def _cum_mi(geom):
    cum = [0.0]
    for a, b in zip(geom, geom[1:]):
        cum.append(cum[-1] + haversine_mi(a, b))
    return cum


def _along(geom, cum):
    """Point at mile m along geom, where cum[i] is the mile of geom[i]."""
    lons, lats = [p[0] for p in geom], [p[1] for p in geom]
    return lambda m: [_interp(m, cum, lons), _interp(m, cum, lats)]


def _clock(stretches):
    """Running (vertex index, drive_s, ferry_s) at each stretch's start, then at the end as index -1."""
    out, drive, ferry = [], 0.0, 0.0
    for i, secs, is_ferry in stretches:
        out.append((i, drive, ferry))
        if is_ferry:
            ferry += secs
        else:
            drive += secs
    return out + [(-1, drive, ferry)]


def _layout(route, depart_ts, interval_mi):
    """Checkpoints (no weather yet), segment spans with their geometry slices, and (drive_s, ferry_s) totals.

    Rest breaks count driving only; ferry crossings add their time to the clock without using drive hours.
    """
    geom, dist = route["geometry"], route["distance_mi"]
    cum = _cum_mi(geom)
    scale = dist / cum[-1] if cum[-1] else 0.0
    cum = [c * scale for c in cum]  # stretch to the router's distance so miles and drive_s agree
    at = _along(geom, cum)
    clock = _clock(route["stretches"])
    marks = [cum[i] for i, _, _ in clock]
    drives = [d for _, d, _ in clock]
    ferries = [f for _, _, f in clock]

    miles = [float(k * interval_mi) for k in range(int(dist // interval_mi) + 1)]
    if miles[-1] < dist:
        miles.append(float(dist))
    checkpoints = []
    for m in miles:
        lon, lat = at(m)
        checkpoints.append({"mile": m, "lat": round(lat, 5), "lon": round(lon, 5),
                            "eta_ts": depart_ts + elapsed_s(_interp(m, marks, drives)) + _interp(m, marks, ferries)})
    spans = [(a, b, [at(a), *map(list, geom[bisect_right(cum, a):bisect_left(cum, b)]), at(b)])
             for a, b in zip(miles, miles[1:])]
    return checkpoints, spans, clock[-1][1:]


def summarize(segments, travel_s):
    by_risk, unknown = [0.0] * LEVELS, 0.0
    for s in segments:
        miles = s["to_mile"] - s["from_mile"]
        if s["risk"] is None:
            unknown += miles
        else:
            by_risk[s["risk"]] += miles
    known = sum(by_risk)
    avg = round(sum(i * m for i, m in enumerate(by_risk)) / known, 1) if known else None
    return {"miles_by_risk": [round(m, 1) for m in by_risk], "unknown_miles": round(unknown, 1),
            "avg_risk": avg, "travel_s": travel_s}


def rank_key(summary):
    m = summary["miles_by_risk"]
    avg = math.inf if summary["avg_risk"] is None else summary["avg_risk"]
    return (m[4], m[3], m[2], avg, summary["travel_s"])


def grid(geometries, radius_mi=30.0, max_cells=300, spacing_mi=1.0):
    """Cell centres within radius_mi of a route point sampled every spacing_mi, coarsening until <= max_cells."""
    pts = []
    for g in geometries:
        cum = _cum_mi(g)
        at = _along(g, cum)
        pts += [at(k * spacing_mi) for k in range(int(cum[-1] // spacing_mi) + 1)] + [g[-1]]
    dlat = radius_mi / 69.0
    step = 0.25
    while True:
        cells = set()
        for lon, lat in pts:
            dlon = dlat / max(math.cos(math.radians(lat)), 0.01)
            for i in range(math.ceil((lat - dlat) / step), math.floor((lat + dlat) / step) + 1):
                for j in range(math.ceil((lon - dlon) / step), math.floor((lon + dlon) / step) + 1):
                    if haversine_mi((j * step, i * step), (lon, lat)) <= radius_mi:
                        cells.add((i * step, j * step))
        if len(cells) <= max_cells:
            return step, sorted(cells)
        step *= 2


def plan(routes, depart, load_lb, interval_mi, fetch_weather):
    """fetch_weather(points, start_ts, n_hours) returns, per (lat, lon) point, n_hours (wind, rain, snow) tuples."""
    depart_ts = depart.timestamp()
    start_ts = int(depart_ts // H * H)
    laid = [_layout(r, depart_ts, interval_mi) for r in routes]
    step, cells = grid([r["geometry"] for r in routes])
    all_cps = [c for cps, _, _ in laid for c in cps]
    last_hour = int((max(c["eta_ts"] for c in all_cps) - start_ts) // H)
    series = iter(fetch_weather([(c["lat"], c["lon"]) for c in all_cps], start_ts, last_hour + 1))

    out = []
    for n, (route, (cps, spans, (drive_s, ferry_s))) in enumerate(zip(routes, laid), 1):
        for c in cps:
            hours = next(series)
            idx = int((c["eta_ts"] - start_ts) // H)
            wind, rain, snow = hours[idx]
            level, cause = risk(wind, rain, snow, load_lb)
            c.update(eta=iso(round(c.pop("eta_ts"))), wind_mph=wind, rain_in_hr=rain, snow_in_hr=snow,
                     risk=level, cause=cause)
        segments = []
        for (a, b, coords), c0, c1 in zip(spans, cps, cps[1:]):
            worse = None if c0["risk"] is None or c1["risk"] is None else max(c0["risk"], c1["risk"])
            segments.append({"from_mile": a, "to_mile": b, "risk": worse, "coords": coords})
        drive_s = round(drive_s)
        travel_s = round(elapsed_s(drive_s) + ferry_s)
        out.append({"id": f"r{n}", "rank": None, "geometry": route["geometry"],
                    "distance_mi": route["distance_mi"], "drive_s": drive_s, "travel_s": travel_s,
                    "checkpoints": cps, "segments": segments, "summary": summarize(segments, travel_s)})

    for rank, r in enumerate(sorted(out, key=lambda r: rank_key(r["summary"])), 1):
        r["rank"] = rank
    best = min(out, key=lambda r: r["rank"], default=None)
    warnings = []
    if best and best["summary"]["miles_by_risk"][4]:
        warnings.append(f"The recommended route still has {best['summary']['miles_by_risk'][4]} miles "
                        "of do not travel conditions. Do not travel at this departure time.")
    unknown = [r["id"] for r in out if r["summary"]["unknown_miles"]]
    if unknown:
        warnings.append(f"No forecast for part of {len(unknown)} route(s) (beyond the forecast range or missing data).")
    if any(r["profile"] == "car" for r in routes):
        warnings.append("This trip is longer than the free truck router allows, so its routes use a car profile "
                        "and may include roads closed to trucks. Enter a HERE API key for truck routing.")
    if len(routes) < 3:
        warnings.append(f"The router returned only {len(routes)} route(s).")

    heat = [{"lat": lat, "lon": lon, "risk": [risk(*v, load_lb)[0] for v in hours]}
            for (lat, lon), hours in zip(cells, fetch_weather(cells, start_ts, WINDOW), strict=True)]
    return {"depart_at": iso(round(depart_ts)), "recommended_id": best and best["id"], "warnings": warnings,
            "routes": out,
            "heatmap": {"hours": [iso(start_ts + i * H) for i in range(WINDOW)], "step_deg": step, "cells": heat}}
