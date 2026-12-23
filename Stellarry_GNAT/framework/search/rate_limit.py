from __future__ import annotations

import threading
import time
from collections import deque

TARGET_RATE = 50.0
HARD_LIMIT = 60
# Maximum number of positions in one game response.
SYSTEM_CAPACITY = 8


class _RollingSecond:
    def __init__(self):
        self.entries = deque()
        self.count = 0

    def delay(self, now: float, count: int) -> float:
        while self.entries and self.entries[0][0] <= now:
            self.count -= self.entries.popleft()[1]
        if self.count + count > HARD_LIMIT:
            return self.entries[0][0] - now
        return 0.0

    def record(self, now: float, count: int) -> None:
        if count:
            self.entries.append((now + 1.0, count))
            self.count += count


class PlanetRateLimit:
    def __init__(self, maximum_per_second: float = TARGET_RATE) -> None:
        self.maximum = min(TARGET_RATE, max(1.0, float(maximum_per_second)))
        self._completed = time.monotonic()
        self._credit = 0.0
        self._window = _RollingSecond()
        self._responses = _RollingSecond()
        self._lock = threading.Lock()

    def before_system(self, cancel: threading.Event) -> bool:
        # The survey has one runtime consumer. Leave room for a whole system
        # before requesting it; charge only actual positions when it returns.
        with self._lock:
            while not cancel.is_set():
                delay = self._responses.delay(time.monotonic(), SYSTEM_CAPACITY)
                if delay <= 0:
                    return True
                if cancel.wait(delay):
                    return False
            return False

    def system_returned(self, count: int) -> None:
        if not 0 <= count <= SYSTEM_CAPACITY:
            raise ValueError("游戏返回的星球数量超出单个星系容量")
        with self._lock:
            self._responses.record(time.monotonic(), count)

    def consume(self, planets: int, cancel: threading.Event | None = None,
                *, started: float | None = None) -> bool:
        """Pace completed systems; never bank idle time for a later burst."""
        planets = max(0, int(planets))
        if planets > HARD_LIMIT:
            raise ValueError("单批星球数超过每秒上限")
        with self._lock:
            base = self._completed if started is None else max(self._completed, started)
            # Smooth adjacent fast/slow systems, never idle or paused time.
            credit = self._credit if base - self._completed < 0.02 else 0.0
            due = base + planets / self.maximum - credit
            paced = False
            guarded = False
            while cancel is None or not cancel.is_set():
                now = time.monotonic()
                guard = self._window.delay(now, planets)
                delay = max(due - now, guard)
                if delay <= 0:
                    self._completed = now
                    if guarded:
                        self._credit = 0.0
                    elif paced:
                        self._credit = min(0.02, now - due)
                    elif started is not None and now - base < 1.0:
                        self._credit = min(SYSTEM_CAPACITY / self.maximum, now - due)
                    else:
                        self._credit = 0.0
                    self._window.record(now, planets)
                    return True
                paced = guard == 0
                guarded = guarded or guard > 0
                if cancel is None:
                    time.sleep(delay)
                elif cancel.wait(delay):
                    return False
            return False
