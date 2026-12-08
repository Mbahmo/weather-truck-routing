"""Pure geometry helpers: distances along a polyline, checkpoints, ETAs, corridor grid."""

import math
from bisect import bisect_right

METERS_PER_MILE = 1609.344
EARTH_RADIUS_M = 6_371_000


def haversine_m(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def cumulative_m(points):
    out = [0.0]
    for a, b in zip(points, points[1:]):
        out.append(out[-1] + haversine_m(a, b))
    return out


def interp(xs, ys, x):
    """Piecewise-linear y(x) for ascending xs; clamps outside the range."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect_right(xs, x) - 1
    span = xs[i + 1] - xs[i]
    t = (x - xs[i]) / span if span else 0.0
    return ys[i] + t * (ys[i + 1] - ys[i])


def point_at(points, cum, d):
    """(lat, lon) at distance d (meters) along the polyline."""
    if d >= cum[-1]:
        return points[-1]
    i = max(bisect_right(cum, d) - 1, 0)
    span = cum[i + 1] - cum[i]
    t = (d - cum[i]) / span if span else 0.0
    a, b = points[i], points[i + 1]
    return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))


def checkpoints(points, route_length_m, interval_miles, eta_offsets_m, eta_seconds):
    """Checkpoints every `interval_miles` plus the destination.

    Positions come from the polyline; distances are rescaled to the provider's route length so
    miles and ETAs match the provider's summary. `eta_offsets_m`/`eta_seconds` map route distance to
    elapsed time (from turn-by-turn guidance), so ETAs follow real road speeds, not an average.
    Each checkpoint covers the stretch halfway to its neighbours; coverage sums to the route length.
    """
    cum = cumulative_m(points)
    scale = route_length_m / cum[-1] if cum[-1] else 1.0
    step = interval_miles * METERS_PER_MILE
    marks = [i * step for i in range(int(route_length_m // step) + 1)]
    if route_length_m - marks[-1] > 1:
        marks.append(route_length_m)

    bounds = [0.0] + [(a + b) / 2 for a, b in zip(marks, marks[1:])] + [route_length_m]
    out = []
    for i, d in enumerate(marks):
        lat, lon = point_at(points, cum, d / scale)
        out.append({
            "mile": round(d / METERS_PER_MILE, 1),
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "elapsed_s": interp(eta_offsets_m, eta_seconds, d),
            "miles": (bounds[i + 1] - bounds[i]) / METERS_PER_MILE,
        })
    return out


def snap(lat, lon, res):
    """Grid node for weather lookups; nearby points share one forecast."""
    return (round(round(lat / res) * res, 4), round(round(lon / res) * res, 4))


def corridor_cells(points, radius_miles, cell_deg):
    """Grid nodes (multiples of cell_deg) within ~radius_miles of the route points."""
    lat_cells = math.ceil(radius_miles / 69.0 / cell_deg)
    cells = set()
    for lat, lon in points:
        lon_cells = math.ceil(radius_miles / (69.0 * max(math.cos(math.radians(lat)), 0.2)) / cell_deg)
        ci, cj = round(lat / cell_deg), round(lon / cell_deg)
        for i in range(ci - lat_cells, ci + lat_cells + 1):
            for j in range(cj - lon_cells, cj + lon_cells + 1):
                if (i, j) in cells:
                    continue
                if haversine_m((lat, lon), (i * cell_deg, j * cell_deg)) <= radius_miles * METERS_PER_MILE:
                    cells.add((i, j))
    return sorted(cells)


def decimate(points, every_m):
    """Keep roughly one point per `every_m` meters (always the first and last)."""
    out, acc = [points[0]], 0.0
    for a, b in zip(points, points[1:]):
        acc += haversine_m(a, b)
        if acc >= every_m:
            out.append(b)
            acc = 0.0
    if out[-1] != points[-1]:
        out.append(points[-1])
    return out
