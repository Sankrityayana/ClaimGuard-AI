import time


class RateLimiter:
    # In-process and per key. A single worker serves the demo, so this is enough, and the
    # limit exists to stop a loop of 18 MB uploads, not to police real traffic.
    def __init__(self, limit=5, window_seconds=60, clock=time.monotonic):
        self.limit = limit
        self.window = window_seconds
        self.clock = clock
        self._hits = {}

    def allow(self, key):
        now = self.clock()
        recent = [stamp for stamp in self._hits.get(key, []) if now - stamp < self.window]
        if len(recent) >= self.limit:
            self._hits[key] = recent
            return False
        recent.append(now)
        self._hits[key] = recent
        return True

    def reset(self, key=None):
        if key is None:
            self._hits.clear()
        else:
            self._hits.pop(key, None)
