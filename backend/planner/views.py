import json
import re
from datetime import UTC, datetime, timedelta

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import core, providers

HERE_KEY = re.compile(r"[A-Za-z0-9_-]{20,128}")


def _error(message, status=400):
    return JsonResponse({"error": message}, status=status)


@csrf_exempt
@require_POST
def plan(request):
    try:
        body = json.loads(request.body)
    except ValueError:
        return _error("Body must be JSON.")
    if not isinstance(body, dict):
        return _error("Body must be a JSON object.")

    origin, destination = body.get("origin"), body.get("destination")
    if not all(isinstance(p, str) and p.strip() for p in (origin, destination)):
        return _error("origin and destination are required.")
    try:
        depart = datetime.fromisoformat(body.get("depart_at"))
    except (TypeError, ValueError):
        depart = None
    if depart is None or depart.tzinfo is None:
        return _error("depart_at must be an ISO datetime with a UTC offset.")
    now = datetime.now(UTC)
    if not now - timedelta(hours=1) <= depart <= now + timedelta(days=7):
        return _error("depart_at must be between 1 hour ago and 7 days ahead.")
    load = body.get("load_lb")
    if isinstance(load, bool) or not isinstance(load, (int, float)) or not 0 <= load <= 200000:
        return _error("load_lb must be a number from 0 to 200000.")
    interval = body.get("interval_mi")
    if isinstance(interval, bool) or interval not in (10, 25, 50):
        return _error("interval_mi must be 10, 25 or 50.")
    here_key = request.headers.get("X-Here-Api-Key", "").strip()
    if here_key and not HERE_KEY.fullmatch(here_key):
        return _error("The HERE API key should be 20 to 128 letters, digits, '-' or '_'.")

    try:
        start = providers.geocode(origin.strip())
        end = providers.geocode(destination.strip())
        result = core.plan(providers.get_routes(start, end, load, depart, here_key), depart, load, interval, providers.get_weather)
    except providers.BadInput as e:
        return _error(str(e))
    except providers.ProviderError as e:
        return _error(f"Upstream service failed: {e}", status=502)
    return JsonResponse({"load_lb": load, "interval_mi": interval, "origin": start, "destination": end, **result})
