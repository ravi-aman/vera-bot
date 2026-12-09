"""Keep a Render free instance awake.

Render spins a free web service down after ~15 minutes without inbound traffic, and a
cold start can take 30-60s (or, as seen in practice, fail with a 502 `no-deploy`).
The judge calls /v1/healthz with a 5s timeout, so a sleeping bot fails evaluation.

When RENDER_EXTERNAL_URL is set (Render injects it) this daemon thread requests the
bot's own public /v1/healthz every KEEPALIVE_INTERVAL_S seconds. The request goes out
through Render's edge, so it counts as inbound traffic. Disable with KEEPALIVE=false.
"""
from __future__ import annotations

import logging
import os
import threading

import httpx

log = logging.getLogger("vera.keepalive")
_started = False


def _loop(url: str, interval: float, stop: threading.Event) -> None:
    while not stop.wait(interval):
        try:
            r = httpx.get(url, timeout=20)
            log.info("keepalive %s -> %s", url, r.status_code)
        except Exception as e:  # never let the pinger crash the app
            log.warning("keepalive failed: %s", e)


def start(stop: threading.Event | None = None) -> bool:
    """Start the pinger once per process. Returns True if a thread was started."""
    global _started
    base = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if _started or not base or os.environ.get("KEEPALIVE", "true").lower() == "false":
        return False
    try:
        interval = max(60.0, float(os.environ.get("KEEPALIVE_INTERVAL_S", "600")))
    except ValueError:
        interval = 600.0
    threading.Thread(target=_loop, args=(f"{base}/v1/healthz", interval, stop or threading.Event()),
                     name="keepalive", daemon=True).start()
    _started = True
    return True
