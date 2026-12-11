"""GPS tracking: Traccar REST client with a built-in simulator when TRACCAR_URL is not set."""
import math
import time
import logging
import requests
from .mapping import traccar_to_position

log = logging.getLogger("norsam.gps")


def fetch_positions(cfg, car_ids):
    if cfg.get("TRACCAR_URL"):
        try:
            r = requests.get(cfg["TRACCAR_URL"].rstrip("/") + "/api/positions",
                             auth=(cfg["TRACCAR_USER"], cfg["TRACCAR_PASS"]), timeout=5)
            r.raise_for_status()
            mapping = {cid: cid for cid in car_ids}  # Traccar deviceId == car id (documented convention)
            return [p for p in (traccar_to_position(x, mapping) for x in r.json()) if p]
        except Exception as e:  # tracker offline -> caller shows last known position
            log.warning("Traccar unavailable: %s", type(e).__name__)
            return []
    lat0, lon0 = cfg["HOME"]
    t = time.time() / 30
    out = []
    for cid in car_ids:
        out.append({"car_id": cid, "latitude": round(lat0 + 0.03 * math.sin(t + cid * 2), 6),
                    "longitude": round(lon0 + 0.04 * math.cos(t * 0.8 + cid * 2), 6),
                    "speed": round(30 + 20 * abs(math.sin(t + cid)), 1), "recorded_at": None})
    return out
