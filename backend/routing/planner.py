"""Builds a trip plan: 3 truck routes, weather at each checkpoint's ETA, risk, recommendation, heatmap."""

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from . import geo, providers, risk

ROUTE_COUNT = 3
# Checkpoints snap to a weather grid so overlapping routes share one forecast. 0.1° (~7 mi) is
# finer than the forecast models; long trips at 10-mile spacing coarsen it to stay within quota.
WEATHER_GRID_DEGS = [0.1, 0.15, 0.2, 0.25]
HEATMAP_HOURS = 48
CORRIDOR_RADIUS_MILES = 30
# Open-Meteo's free tier counts each location as one call (600/min). One plan stays near half that.
MAX_CHECKPOINT_NODES = 220
MAX_WEATHER_NODES = 300
MIN_HEATMAP_NODES = 60
HEATMAP_CELL_SIZES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0, 1.5, 2.0]  # multiples of WEATHER_GRID_DEG


def plan_trip(origin_q, destination_q, depart_at, load_lb, interval_miles):
    with ThreadPoolExecutor(max_workers=2) as pool:
        origin, destination = pool.map(providers.geocode, [origin_q, destination_q])
    a, b = (origin["lat"], origin["lon"]), (destination["lat"], destination["lon"])

    routes = _three_routes(a, b, depart_at, load_lb)
    for i, r in enumerate(routes):
        r["checkpoints"] = geo.checkpoints(
            r["points"], r["length_m"], interval_miles, r["eta_offsets_m"], r["eta_seconds"]
        )
        r["id"] = i

    # One weather fetch for every checkpoint and heatmap cell, over the whole time window.
    start = depart_at.replace(minute=0, second=0, microsecond=0)
    # Whole 12-hour blocks, so the next plan from the same hour can reuse cached forecasts.
    hours = max(HEATMAP_HOURS, (max(r["duration_s"] for r in routes) + 7200) / 3600)
    end = start + timedelta(hours=12 * math.ceil(hours / 12))
    all_cps = [cp for r in routes for cp in r["checkpoints"]]
    for grid in WEATHER_GRID_DEGS:
        cp_nodes = {geo.snap(cp["lat"], cp["lon"], grid) for cp in all_cps}
        if len(cp_nodes) <= MAX_CHECKPOINT_NODES:
            break
    heat_cell, heat_nodes = _heatmap_grid(routes, MAX_WEATHER_NODES - len(cp_nodes))
    weather = providers.hourly_weather(sorted(cp_nodes | set(heat_nodes)), start, end)

    out_routes = []
    for r in routes:
        cps = [_score_checkpoint(cp, weather, grid, start, depart_at, load_lb) for cp in r["checkpoints"]]
        out_routes.append({
            "id": r["id"],
            "label": f"Route {'ABC'[r['id']]}",
            "distance_mi": round(r["length_m"] / geo.METERS_PER_MILE, 1),
            "duration_s": r["duration_s"],
            "arrival": (depart_at + timedelta(seconds=r["duration_s"])).isoformat(),
            "geometry": [[round(lon, 5), round(lat, 5)] for lat, lon in r["points"]],
            "checkpoints": cps,
            "summary": risk.summarize(cps),
        })
    reason = risk.rank_routes(out_routes)
    for rank, r in enumerate(out_routes):
        r["rank"] = rank
        r["recommended"] = rank == 0

    return {
        "origin": origin,
        "destination": destination,
        "departure": depart_at.isoformat(),
        "load_lb": load_lb,
        "interval_miles": interval_miles,
        "weather_grid_deg": grid,
        "routes": out_routes,
        "recommendation": {"route_id": out_routes[0]["id"], "reason": reason},
        "heatmap": _heatmap(heat_nodes, heat_cell, weather, start, load_lb),
    }


def _three_routes(a, b, depart_at, load_lb):
    routes = providers.truck_routes([a, b], depart_at, load_lb, ROUTE_COUNT - 1)
    if len(routes) >= ROUTE_COUNT:
        return routes[:ROUTE_COUNT]
    # Too few alternatives (common on short trips): force detours through points beside the
    # midpoint of the main route, on each side, and keep the ones that are actually different.
    main = routes[0]["points"]
    mid = main[len(main) // 2]
    straight = geo.haversine_m(a, b)
    dlat, dlon = b[0] - a[0], (b[1] - a[1]) * math.cos(math.radians(mid[0]))
    norm = math.hypot(dlat, dlon) or 1.0
    offset_deg = 0.12 * straight / 111_000
    vias = [
        (mid[0] + s * offset_deg * -dlon / norm, mid[1] + s * offset_deg * dlat / norm / math.cos(math.radians(mid[0])))
        for s in (1, -1)
    ]

    def detour(via):
        try:
            return providers.truck_routes([a, via, b], depart_at, load_lb, 0)[0]
        except providers.ProviderError:
            return None  # via point unreachable (water, no roads); just skip it

    with ThreadPoolExecutor(max_workers=2) as pool:
        for r in pool.map(detour, vias):
            if r and len(routes) < ROUTE_COUNT and not any(_same_route(r, x) for x in routes):
                routes.append(r)
    return routes


def _same_route(r1, r2):
    return abs(r1["length_m"] - r2["length_m"]) < 0.005 * r2["length_m"] and abs(
        r1["duration_s"] - r2["duration_s"]
    ) < 0.005 * r2["duration_s"]


def _hour_index(t, start, n):
    return min(max(round((t - start).total_seconds() / 3600), 0), n - 1)


def _score_checkpoint(cp, weather, grid, start, depart_at, load_lb):
    w = weather[geo.snap(cp["lat"], cp["lon"], grid)]
    eta = depart_at + timedelta(seconds=cp["elapsed_s"])
    h = _hour_index(eta, start, len(w["wind"]))
    level, reasons = risk.classify(w["wind"][h], w["rain"][h], w["snow"][h], load_lb)
    return {
        "mile": cp["mile"],
        "lat": cp["lat"],
        "lon": cp["lon"],
        "eta": eta.isoformat(),
        "miles": round(cp["miles"], 2),
        "wind_mph": round(w["wind"][h], 1),
        "gust_mph": round(w["gust"][h], 1),
        "rain_in_hr": round(w["rain"][h], 3),
        "snow_in_hr": round(w["snow"][h], 2),
        "level": level,
        "level_name": risk.LEVEL_NAMES[level],
        "reasons": reasons,
    }


def _heatmap_grid(routes, budget):
    budget = max(budget, MIN_HEATMAP_NODES)
    samples = [p for r in routes for p in geo.decimate(r["points"], 8 * geo.METERS_PER_MILE)]
    for cell in HEATMAP_CELL_SIZES:
        cells = geo.corridor_cells(samples, CORRIDOR_RADIUS_MILES, cell)
        if len(cells) <= budget or cell == HEATMAP_CELL_SIZES[-1]:
            return cell, [(round(i * cell, 4), round(j * cell, 4)) for i, j in cells[:budget]]


def _heatmap(nodes, cell, weather, start, load_lb):
    hours = HEATMAP_HOURS + 1
    cells = []
    for lat, lon in nodes:
        w = weather[(lat, lon)]
        cells.append({
            "lat": lat,
            "lon": lon,
            "risk": [risk.classify(w["wind"][h], w["rain"][h], w["snow"][h], load_lb)[0] for h in range(hours)],
            "wind": [round(x) for x in w["wind"][:hours]],
            "rain": [round(x, 2) for x in w["rain"][:hours]],
            "snow": [round(x, 1) for x in w["snow"][:hours]],
        })
    return {"start": start.isoformat(), "hours": hours, "cell_deg": cell, "cells": cells}
