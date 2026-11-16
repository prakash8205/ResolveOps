"""Global request gate: at most ONE in-flight chat request, and >= min_interval between request starts.

Why: the group key allows 1 active request (a 2nd concurrent one gets HTTP 429) and 60 requests/min.
- threading.Lock      -> serialises threads inside one process (FastAPI worker threads, Streamlit)
- fcntl.flock on file -> serialises separate processes on this machine (API + eval run + UI)
- timestamp in file   -> spaces request starts by min_interval_s across all those processes
Teammates on other machines share the key too; their collisions surface as 429 and are retried.
.NET analogy: a named system-wide Mutex plus a rate limiter (System.Threading.RateLimiting).
"""
from __future__ import annotations

import fcntl
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator


class RequestGate:
    def __init__(self, lock_file: Path, min_interval_s: float = 1.0,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time) -> None:
        self.lock_file = Path(lock_file)
        self.min_interval_s = min_interval_s
        self._sleep, self._clock = sleep, clock
        self._thread_lock = threading.Lock()
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def acquire(self) -> Iterator[float]:
        """Block until this caller may send a request. Yields seconds spent waiting."""
        started = self._clock()
        with self._thread_lock, self.lock_file.open("a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                f.seek(0)
                raw = f.read().strip()
                last_start = float(raw) if raw else 0.0
                wait = last_start + self.min_interval_s - self._clock()
                if wait > 0:
                    self._sleep(wait)
                f.seek(0)
                f.truncate()
                f.write(f"{self._clock():.3f}")
                f.flush()
                yield self._clock() - started
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
