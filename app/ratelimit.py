"""Per-user rate limit backed by Embr's embedded Valkey (Redis-compatible)."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from functools import lru_cache

import redis

logger = logging.getLogger(__name__)

# Default: 10 requests per 60 seconds per user.
DEFAULT_LIMIT = int(os.environ.get("RATE_LIMIT", "10"))
DEFAULT_WINDOW_SEC = int(os.environ.get("RATE_LIMIT_WINDOW_SEC", "60"))


@dataclass
class RateDecision:
    allowed: bool
    remaining: int
    reset_at: int  # epoch seconds


@lru_cache(maxsize=1)
def get_redis() -> redis.Redis | None:
    url = os.environ.get("CACHE_URL") or os.environ.get("REDIS_URL")
    if not url:
        logger.warning("CACHE_URL/REDIS_URL not set — rate limiter disabled")
        return None
    try:
        client = redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        logger.info("Connected to cache at %s", url.split("@")[-1])
        return client
    except Exception as exc:  # noqa: BLE001
        logger.warning("Cache connect failed (%s), rate limiter disabled", exc)
        return None


def check_and_consume(
    user_id: str,
    limit: int = DEFAULT_LIMIT,
    window_sec: int = DEFAULT_WINDOW_SEC,
) -> RateDecision:
    """Sliding-window-ish (fixed-window in practice) rate limit per user."""
    r = get_redis()
    if r is None:
        return RateDecision(allowed=True, remaining=limit, reset_at=int(time.time()) + window_sec)

    now = int(time.time())
    window = now // window_sec
    key = f"rl:{user_id}:{window}"
    try:
        pipe = r.pipeline()
        pipe.incr(key, 1)
        pipe.expire(key, window_sec + 5)
        count, _ = pipe.execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Rate limit redis failure (%s), allowing", exc)
        return RateDecision(allowed=True, remaining=limit, reset_at=now + window_sec)

    remaining = max(0, limit - int(count))
    reset_at = (window + 1) * window_sec
    return RateDecision(allowed=int(count) <= limit, remaining=remaining, reset_at=reset_at)
