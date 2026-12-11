"""Redis cache for read-heavy endpoints, with an in-memory fallback so the app runs anywhere."""
import json
import logging
import time

log = logging.getLogger("norsam.cache")


class Cache:
    def __init__(self, url=""):
        self.mode, self.r, self.mem = "memory", None, {}
        if url:
            try:
                import redis
                r = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=2)
                r.ping()
                self.r, self.mode = r, "redis"
            except Exception as e:  # noqa
                log.warning("Redis unavailable (%s); using in-memory cache", type(e).__name__)

    def get(self, key):
        try:
            if self.r:
                v = self.r.get(key)
                return json.loads(v) if v else None
        except Exception:
            log.exception("cache get failed")
            return None
        v = self.mem.get(key)
        if v and v[0] > time.time():
            return v[1]
        self.mem.pop(key, None)
        return None

    def set(self, key, value, ttl=60):
        try:
            if self.r:
                self.r.setex(key, ttl, json.dumps(value))
                return
        except Exception:
            log.exception("cache set failed")
            return
        self.mem[key] = (time.time() + ttl, value)

    def invalidate(self, prefix):
        try:
            if self.r:
                for k in self.r.scan_iter(prefix + "*"):
                    self.r.delete(k)
                return
        except Exception:
            log.exception("cache invalidate failed")
            return
        for k in [k for k in self.mem if k.startswith(prefix)]:
            del self.mem[k]
