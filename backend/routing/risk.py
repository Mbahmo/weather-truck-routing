"""Weather risk rules and route recommendation, straight from the spec.

Levels are ordered integers so "worse" is simply "greater".
Band boundaries are lower-inclusive (a value on a boundary takes the worse band),
except the "No Travel" rain/snow bands, which the spec defines as strictly greater.
"""

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = range(5)
LEVEL_NAMES = ["Low", "Moderate", "High", "Severe", "No Travel"]


def wind_level(mph):
    if mph < 25:
        return LOW
    if mph < 35:
        return MODERATE
    if mph < 45:
        return HIGH
    if mph < 55:
        return SEVERE
    return NO_TRAVEL


def _precip_level(rate, moderate, high, severe, no_travel):
    if rate < moderate:
        return LOW
    if rate < high:
        return MODERATE
    if rate < severe:
        return HIGH
    if rate <= no_travel:
        return SEVERE
    return NO_TRAVEL


def rain_level(in_per_hr):
    return _precip_level(in_per_hr, 0.10, 0.25, 0.50, 1.00)


def snow_level(in_per_hr):
    return _precip_level(in_per_hr, 0.5, 1.0, 2.0, 3.0)


def classify(wind_mph, rain_in_hr, snow_in_hr, load_lb):
    """Return (level, reasons) for one checkpoint/hour of weather and a given load."""
    wind = wind_level(wind_mph)
    # Load rules only ever make wind worse, never better.
    if wind == SEVERE and load_lb > 30_000:
        wind = NO_TRAVEL
        wind_reason = f"Wind {wind_mph:.0f} mph with load over 30,000 lb"
    elif wind == HIGH and load_lb > 40_000:
        wind = SEVERE
        wind_reason = f"Wind {wind_mph:.0f} mph with load over 40,000 lb"
    else:
        wind_reason = f"Wind {wind_mph:.0f} mph"

    parts = [
        (wind, wind_reason),
        (rain_level(rain_in_hr), f"Rain {rain_in_hr:.2f} in/hr"),
        (snow_level(snow_in_hr), f"Snow {snow_in_hr:.2f} in/hr"),
    ]
    level = max(p[0] for p in parts)
    reasons = [f"{text}: {LEVEL_NAMES[lvl]}" for lvl, text in parts if lvl == level and lvl > LOW]
    return level, reasons


def summarize(checkpoints):
    """Mile-weighted totals for a route. Each checkpoint carries `miles` (the stretch it covers)."""
    miles_by_level = [0.0] * 5
    for cp in checkpoints:
        miles_by_level[cp["level"]] += cp["miles"]
    total = sum(miles_by_level) or 1.0
    return {
        "miles_by_level": {LEVEL_NAMES[i]: round(m, 1) for i, m in enumerate(miles_by_level)},
        "avg_risk": round(sum(i * m for i, m in enumerate(miles_by_level)) / total, 2),
        "max_level": max((cp["level"] for cp in checkpoints), default=LOW),
    }


# Spec order: fewest Severe miles, fewest High miles, lowest average risk, shortest time.
# No Travel miles come first: a route the rules forbid can never beat one they allow.
CRITERIA = [
    ("No Travel miles", lambda r: r["summary"]["miles_by_level"]["No Travel"]),
    ("Severe miles", lambda r: r["summary"]["miles_by_level"]["Severe"]),
    ("High miles", lambda r: r["summary"]["miles_by_level"]["High"]),
    ("average risk", lambda r: r["summary"]["avg_risk"]),
    ("travel time", lambda r: r["duration_s"]),
]


def rank_routes(routes):
    """Sort routes best-first in place and return a one-line reason for the winner."""
    routes.sort(key=lambda r: tuple(f(r) for _, f in CRITERIA))
    if len(routes) < 2:
        return "Only one route available."
    best, runner_up = routes[0], routes[1]
    for i, (name, f) in enumerate(CRITERIA):
        if f(best) != f(runner_up):
            a, b = f(best), f(runner_up)
            if name == "travel time":
                a, b = f"{a / 3600:.1f} h", f"{b / 3600:.1f} h"
            tied = f"; tied on {', '.join(n for n, _ in CRITERIA[:i])}" if i else ""
            return f"Lowest {name}: {a} vs {b} on {runner_up['label']}{tied}."
    return "Routes tie on every criterion."
