import json
import logging
from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .planner import plan_trip
from .providers import ProviderError

log = logging.getLogger(__name__)

INTERVALS = (10, 25, 50)
MAX_LOAD_LB = 120_000
MAX_DAYS_AHEAD = 7  # forecasts get unreliable past this; Open-Meteo stops at 16 days anyway


def _bad(msg):
    return JsonResponse({"error": msg}, status=400)


@require_POST
def plan(request):
    try:
        body = json.loads(request.body)
        origin = str(body["origin"]).strip()
        destination = str(body["destination"]).strip()
        load_lb = float(body["load_lb"])
        interval = int(body["interval_miles"])
        depart_at = datetime.fromisoformat(str(body["departure"]).replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError):
        return _bad("Send origin, destination, departure (ISO 8601), load_lb and interval_miles.")

    if not (0 < len(origin) <= 200 and 0 < len(destination) <= 200):
        return _bad("Origin and destination are required (max 200 characters).")
    if not 0 <= load_lb <= MAX_LOAD_LB:
        return _bad(f"Load weight must be between 0 and {MAX_LOAD_LB:,} lb.")
    if interval not in INTERVALS:
        return _bad("Sampling interval must be 10, 25 or 50 miles.")
    if depart_at.tzinfo is None:
        return _bad("Departure must include a time zone offset.")
    now = datetime.now(timezone.utc)
    if not now - timedelta(hours=1) <= depart_at <= now + timedelta(days=MAX_DAYS_AHEAD):
        return _bad(f"Departure must be between now and {MAX_DAYS_AHEAD} days ahead.")

    try:
        result = plan_trip(origin, destination, depart_at.astimezone(timezone.utc), load_lb, interval)
    except ProviderError as exc:
        return JsonResponse({"error": str(exc)}, status=502)
    except Exception:
        log.exception("plan_trip failed")
        return JsonResponse({"error": "Unexpected server error."}, status=500)
    return JsonResponse(result)
