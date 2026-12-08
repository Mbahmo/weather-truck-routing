# Weather-Aware Truck Routing

React + Django app that gives a truck driver 3 route options, samples the forecast at each
checkpoint **at the truck's ETA**, classifies weather risk with the load rules, and recommends the
safest route. A corridor heatmap with a 0–48 h slider shows how weather moves along the trip.

**Live:** https://weather-truck-routing-blond.vercel.app

## Architecture

```
React (Vite, MapLibre)  ──POST /api/plan──▶  Django (Vercel Python function)
                                              ├─ TomTom Search      geocode origin/destination
                                              ├─ TomTom Routing     truck routes (vehicle weight, traffic)
                                              └─ Open-Meteo         hourly forecast for every checkpoint + heatmap cell
```

One request returns everything: routes, scored checkpoints, recommendation and 49 hours of heatmap
data. The slider never calls the server. On Vercel, `/api/*` is routed to Django through
[`api/index.py`](api/index.py); everything else is the static React build.

| File | Role |
|------|------|
| [`backend/routing/planner.py`](backend/routing/planner.py) | Orchestrates one plan: geocode, routes, checkpoints, weather, scoring, heatmap |
| [`backend/routing/providers.py`](backend/routing/providers.py) | TomTom and Open-Meteo clients, forecast cache |
| [`backend/routing/geo.py`](backend/routing/geo.py) | Distances, checkpoints, ETAs, corridor grid |
| [`backend/routing/risk.py`](backend/routing/risk.py) | Risk table, load rules, route ranking |
| [`backend/routing/views.py`](backend/routing/views.py) | `POST /api/plan`, input validation |
| [`frontend/src/MapView.jsx`](frontend/src/MapView.jsx) | Map: routes, checkpoints, heatmap, truck marker |

## How a plan is built

1. **Geocode.** Origin and destination via TomTom Search, both at once. US matches are preferred
   (unrestricted search reads "Golden, CO" as Golden, BC); other countries are the fallback.
2. **Routes.** TomTom truck routing (`travelMode=truck`, gross weight = load + 35,000 lb
   tractor-trailer tare, traffic on, `maxAlternatives=2`). If TomTom returns fewer than 3 routes
   (common on short trips), the backend forces detours through points beside the route midpoint
   and keeps only the ones that actually differ.
3. **Checkpoints.** Every 10 / 25 / 50 miles plus the destination.
   - **ETA** comes from TomTom's turn-by-turn guidance (distance → elapsed time), so a slow mountain
     pass gets a later ETA than an average-speed estimate would give.
   - **Coverage:** each checkpoint covers the stretch halfway to its neighbours, so checkpoint miles
     add up exactly to the route length.
4. **Weather.** One Open-Meteo fetch for every checkpoint and heatmap cell: sustained 10 m wind
   (mph), rain + showers (in/hr), snowfall (in/hr).
   - Each checkpoint reads the forecast hour nearest **its own ETA**, not the departure time.
   - Points snap to a 0.1° grid (~7 mi, finer than the forecast models) so overlapping routes share
     one forecast. Very long trips at 10-mile spacing coarsen this grid (up to 0.25°) to stay inside
     the free quota; the response reports the grid used as `weather_grid_deg`.
   - Forecasts are cached for 30 minutes per warm instance.
5. **Risk.** The PDF table, exactly. The worst of wind, rain and snow wins. Load rules then apply:
   - ≥55 mph → No Travel for any load
   - 45–54 mph with >30,000 lb → No Travel
   - 35–44 mph with >40,000 lb → Severe
6. **Recommendation.** Routes sort by, in order:
   1. No Travel miles
   2. Severe miles
   3. High miles
   4. Mile-weighted average risk (Low = 0 … No Travel = 4)
   5. Travel time

   The response says which criterion decided it, e.g. *"Lowest travel time: 7.6 h vs 8.0 h on
   Route B; tied on No Travel miles, Severe miles, High miles, average risk."*
7. **Heatmap.** Grid cells within 30 miles of any route, risk for every hour 0–48 after departure,
   using the same rules and load.

## The UI

- **Sidebar:** form, recommendation reason, one card per route (miles, time, arrival, a bar of
  miles per risk level, No Travel warning). Below it, the checkpoint table for the selected route;
  click a row to fly to that checkpoint on the map.
- **Map** (MapLibre, OpenFreeMap tiles): all 3 routes, the selected one blue and thicker.
  Checkpoint dots coloured by risk; click one for ETA, wind, gusts, rain, snow and the reason for its
  rating. A label on each route shows its time and severe miles. Hover the heatmap for the weather
  in that cell at the slider hour.
- **Slider:** each heatmap cell stores one property per hour (`h0`…`h48`), so moving the slider is
  a single MapLibre paint-property change rendered on the GPU: no network call, no React re-render.
  The 🚚 marker shows where the selected route's truck is at that hour.

## Assumptions and choices

- Band boundaries are lower-inclusive: a value on a boundary takes the worse band (exactly 35 mph
  is High). "No Travel" for rain/snow is strictly greater than 1.00 / 3.0 in/hr, as the table says.
- No Travel miles rank before Severe miles: a route the rules forbid never wins.
- Wind uses sustained speed; gusts are shown in checkpoint details but do not drive the rating.
- Departure must be within 7 days; forecast quality drops after that.
- Driver breaks and hours-of-service are not modelled.

## Run locally

Needs Python 3.12+, Node 20+, and a free TomTom API key from https://developer.tomtom.com
(Dashboard → Keys; the default key covers Search and Routing).

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
export TOMTOM_API_KEY=...                                            # PowerShell: $env:TOMTOM_API_KEY="..."
cd backend && ../.venv/bin/python manage.py runserver                # API on :8000

npm install --prefix frontend
npm run dev --prefix frontend                                        # UI on :5173, proxies /api to :8000
```

Tests (risk bands, load rules, ranking order, checkpoint maths, forecast cache, full endpoint with
faked providers):

```bash
cd backend && ../.venv/bin/python manage.py test
```

## Deploy (Vercel, free Hobby plan)

[`vercel.json`](vercel.json) builds the React app as static files and serves Django as a Python
function at `/api/*`. Set `TOMTOM_API_KEY` in the Vercel project's environment variables. Every
push to `main` deploys.

## Limits

- Open-Meteo's free tier allows 600 locations per minute, per IP; one uncached plan uses at most
  ~300. Vercel functions share outbound IPs, so a burst of plans can still hit the limit; the app
  then says "try again in a minute".
- TomTom's free tier allows 2,500 requests per day; one plan uses 3–5.
