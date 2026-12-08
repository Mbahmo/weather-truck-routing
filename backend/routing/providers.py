"""Third-party APIs: TomTom (geocoding, truck routing) and Open-Meteo (hourly forecast)."""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote

import requests

TIMEOUT_S = 15
LB_PER_KG = 2.20462
# TomTom wants gross vehicle weight; the user enters cargo only.
TRACTOR_TRAILER_TARE_LB = 35_000
OPEN_METEO_BATCH = 100  # locations per request; keeps the URL short


class ProviderError(Exception):
    """An upstream API failed or returned something unusable. Message is safe to show users."""


def _tomtom_key():
    key = os.environ.get("TOMTOM_API_KEY", "").strip()
    if not key:
        raise ProviderError("Server is missing TOMTOM_API_KEY.")
    return key


def _get(url, params, what):
    try:
        resp = requests.get(url, params=params, timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise ProviderError(f"{what} service unreachable.") from exc
    if resp.status_code == 429:
        raise ProviderError(f"{what} service rate limit reached; try again in a minute.")
    if resp.status_code >= 400:
        raise ProviderError(f"{what} service error ({resp.status_code}).")
    return resp.json()


def geocode(query):
    # US first: unrestricted search reads "Golden, CO" as Golden, BC. Fall back for other countries.
    results = []
    for country in ({"countrySet": "US"}, {}):
        data = _get(
            f"https://api.tomtom.com/search/2/geocode/{quote(query, safe='')}.json",
            {"key": _tomtom_key(), "limit": 1, **country},
            "Geocoding",
        )
        results = data.get("results") or []
        if results:
            break
    if not results:
        raise ProviderError(f"Could not find '{query}'.")
    r = results[0]
    return {
        "name": r.get("address", {}).get("freeformAddress", query),
        "lat": r["position"]["lat"],
        "lon": r["position"]["lon"],
    }


def truck_routes(stops, depart_at, load_lb, max_alternatives):
    """TomTom truck routes through `stops` [(lat, lon), ...].

    Returns [{points, length_m, duration_s, eta_offsets_m, eta_seconds}], best first.
    """
    locations = ":".join(f"{lat},{lon}" for lat, lon in stops)
    now = datetime.now(timezone.utc)
    data = _get(
        f"https://api.tomtom.com/routing/1/calculateRoute/{locations}/json",
        {
            "key": _tomtom_key(),
            "travelMode": "truck",
            "vehicleCommercial": "true",
            "vehicleWeight": round((load_lb + TRACTOR_TRAILER_TARE_LB) / LB_PER_KG),
            "maxAlternatives": max_alternatives,
            "routeType": "fastest",
            "traffic": "true",
            "instructionsType": "coded",
            "departAt": "now" if depart_at <= now else depart_at.isoformat(timespec="seconds"),
        },
        "Routing",
    )
    routes = []
    for r in data.get("routes") or []:
        points = [(p["latitude"], p["longitude"]) for leg in r["legs"] for p in leg["points"]]
        length = r["summary"]["lengthInMeters"]
        duration = r["summary"]["travelTimeInSeconds"]
        offsets, seconds = [0.0], [0.0]
        for ins in (r.get("guidance") or {}).get("instructions", []):
            off, t = ins.get("routeOffsetInMeters"), ins.get("travelTimeInSeconds")
            if off is not None and t is not None and off > offsets[-1] and t >= seconds[-1]:
                offsets.append(float(off))
                seconds.append(float(t))
        if offsets[-1] < length:
            offsets.append(float(length))
            seconds.append(float(duration))
        routes.append({
            "points": points,
            "length_m": length,
            "duration_s": duration,
            "eta_offsets_m": offsets,
            "eta_seconds": seconds,
        })
    if not routes:
        raise ProviderError("No truck route found between these places.")
    return routes


# Forecasts update hourly; reuse them across requests on a warm instance so repeated plans
# don't spend Open-Meteo's per-minute location quota. {(node, start): (fetched_at, end, series)}
_CACHE = {}
CACHE_TTL_S = 30 * 60


def hourly_weather(nodes, start, end):
    """Hourly forecast per (lat, lon) node for UTC hours start..end inclusive (series may run longer).

    Returns {node: {"wind": [...], "gust": [...], "rain": [...], "snow": [...]}} where index 0 is `start`.
    Wind in mph; rain (rain + showers) and snow in inches per hour.
    """
    now = time.monotonic()
    out, missing = {}, []
    for node in nodes:
        hit = _CACHE.get((node, start))
        if hit and now - hit[0] < CACHE_TTL_S and hit[1] >= end:
            out[node] = hit[2]
        else:
            missing.append(node)
    if len(_CACHE) > 20_000:
        _CACHE.clear()
    out.update(_fetch_weather(missing, start, end))
    for node in missing:
        _CACHE[(node, start)] = (now, end, out[node])
    return out


def _fetch_weather(nodes, start, end):
    fmt = "%Y-%m-%dT%H:%M"
    batches = [nodes[i:i + OPEN_METEO_BATCH] for i in range(0, len(nodes), OPEN_METEO_BATCH)]

    def fetch(batch):
        data = _get(
            "https://api.open-meteo.com/v1/forecast",
            {
                "latitude": ",".join(str(n[0]) for n in batch),
                "longitude": ",".join(str(n[1]) for n in batch),
                "hourly": "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "timezone": "GMT",
                "start_hour": start.strftime(fmt),
                "end_hour": end.strftime(fmt),
            },
            "Weather",
        )
        return data if isinstance(data, list) else [data]

    out = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for batch, results in zip(batches, pool.map(fetch, batches)):
            for node, res in zip(batch, results):
                h = res["hourly"]
                zero = lambda xs: [x or 0.0 for x in xs]  # noqa: E731 - nulls mean no data; treat as calm
                out[node] = {
                    "wind": zero(h["wind_speed_10m"]),
                    "gust": zero(h["wind_gusts_10m"]),
                    "rain": [a + b for a, b in zip(zero(h["rain"]), zero(h["showers"]))],
                    "snow": zero(h["snowfall"]),
                }
    return out
