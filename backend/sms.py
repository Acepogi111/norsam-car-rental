"""SMS gateway client (Semaphore). Simulated when no API key is configured."""
import logging
import requests
from .mapping import sms_to_semaphore

log = logging.getLogger("norsam.sms")
SEMAPHORE_URL = "https://api.semaphore.co/api/v4/messages"


def send_sms(cfg, sms: dict) -> str:
    # Demo hook: numbers ending in 0000 always fail -> shows retry + Dead Letter Queue
    if sms["to"].endswith("0000"):
        raise RuntimeError("SMS gateway rejected the number")
    if not cfg.get("SEMAPHORE_API_KEY"):
        log.info("SMS (simulated) to %s: %s", sms["to"], sms["message"])
        return "simulated"
    r = requests.post(SEMAPHORE_URL, data=sms_to_semaphore(sms, cfg["SEMAPHORE_API_KEY"]), timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"Semaphore HTTP {r.status_code}")
    log.info("SMS sent via Semaphore to %s", sms["to"])
    return "semaphore"
