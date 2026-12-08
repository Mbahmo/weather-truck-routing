# Weather-Aware Truck Routing

React + Django app that gives a truck driver 3 route options, samples the forecast at each
checkpoint **at the truck's ETA**, classifies weather risk with the load rules, and recommends the
safest route. A corridor heatmap with a 0–48 h slider shows how weather moves along the trip.

## How it works

```
React (Vite, MapLibre)  ──POST /api/plan──▶  Django (Vercel Python function)
                                              ├─ TomTom Search      geocode origin/destination
                                              ├─ TomTom Routing     truck routes (vehicle weight, traffic)
                                              └─ Open-Meteo         hourly forecast for every checkpoint + heatmap cell
```

One request returns everything: routes, scored checkpoints, recommendation and 49 hours of heatmap
data. The slider never calls the server.

1. **Routes.** TomTom truck routing with `maxAlternatives=2`. Gross weight sent to TomTom is
   load + 35,000 lb tractor-trailer tare. If TomTom returns fewer than 3 routes (common on short
   trips), the backend forces detours through points beside the route midpoint and keeps the ones
   that differ. See `backend/routing/planner.py`.
2. **Checkpoints.** Every 10 / 25 / 50 miles plus the destination. ETAs come from TomTom's
   turn-by-turn guidance (distance → elapsed time), so slow mountain stretches get later ETAs than an
   average-speed estimate would give. Each checkpoint covers the stretch halfway to its neighbours,
   so checkpoint miles add up to the route length. See `backend/routing/geo.py`.
3. **Weather.** Open-Meteo hourly: sustained 10 m wind (mph), rain + showers (in/hr), snowfall
   (in/hr). Each checkpoint uses the forecast hour nearest its ETA. Points snap to a 0.1° grid (~7 mi,
   finer than the forecast models) so overlapping routes share one forecast. Very long trips at
   10-mile spacing coarsen this grid (up to 0.25°) to stay inside the free API quota; the response
   reports the grid used as `weather_grid_deg`. Forecasts are cached for 30 minutes per warm instance.
4. **Risk.** `backend/routing/risk.py` implements the table exactly. The worst of wind, rain and snow
   wins. Load rules: ≥55 mph is No Travel for any load; 45–54 mph with >30,000 lb is No Travel;
   35–44 mph with >40,000 lb is Severe.
5. **Recommendation.** Routes sort by: No Travel miles, Severe miles, High miles, mile-weighted
   average risk (0 = Low … 4 = No Travel), travel time. The UI states which criterion decided it.
6. **Heatmap.** Grid cells within 30 miles of any route, hourly risk for 0–48 h from departure.
   Each cell stores one property per hour, so moving the slider is a single MapLibre paint-property
   change rendered on the GPU.

### Assumptions and choices

- Band boundaries are lower-inclusive (exactly 35 mph is High). "No Travel" for rain/snow is
  strictly greater than 1.00 / 3.0 in/hr, as the table says.
- No Travel miles rank before Severe miles: a route the rules forbid never wins.
- Wind uses sustained speed; gusts are shown in checkpoint details but do not drive the rating.
- Departure must be within 7 days; forecast quality drops after that.
- Driver breaks and hours-of-service are not modelled.

## Run locally

Needs Python 3.12+, Node 20+, and a free TomTom API key from https://developer.tomtom.com.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
export TOMTOM_API_KEY=...                                            # PowerShell: $env:TOMTOM_API_KEY="..."
cd backend && ../.venv/bin/python manage.py runserver                # API on :8000

npm install --prefix frontend
npm run dev --prefix frontend                                        # UI on :5173, proxies /api to :8000
```

Tests (risk rules, ranking, checkpoint maths, full endpoint with faked providers):

```bash
cd backend && ../.venv/bin/python manage.py test
```

## Deploy (Vercel, free Hobby plan)

`vercel.json` builds the React app as static files and serves Django as a Python function at
`/api/*`. Set `TOMTOM_API_KEY` in the Vercel project's environment variables. Every push to `main`
deploys.

## Limits

- Open-Meteo's free tier allows 600 locations per minute, per IP; one uncached plan uses at most
  ~300. Vercel functions share outbound IPs, so a burst of plans can still hit the limit; the app
  then says "try again in a minute".
- TomTom's free tier allows 2,500 requests per day; one plan uses 3–5.
