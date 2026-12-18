"""Forecast only from timed observations. Never charge a skipped operation."""
import json
from pathlib import Path
from time import monotonic

from .config import write_json


class Estimate:
    def __init__(self, path=None, clock=monotonic):
        self.path, self.clock = path, clock
        self.start = self.since = clock()
        self.paused = 0
        self.current = None
        self.plan = {}
        self.rates = {}
        self.percent = 0
        if path:
            try:
                self.rates = {k: float(v) for k, v in json.loads(Path(path).read_text()).items()
                              if isinstance(v, (int, float)) and 0 < v < 86400}
            except (OSError, ValueError, AttributeError):
                pass

    def observe(self, name, done, total):
        now = self.clock() - self.paused
        if self.current != name:
            self.current, self.since, self.baseline = name, now, done
        if total <= 0:
            return self.percent
        count = done - self.baseline
        span = now - self.since
        if count > 0 and span > 0 and (done == total or count >= 2 and span >= 2):
            self.rates[name] = span / count
        self.plan[name] = max(0, total - done)
        if any(n and k not in self.rates for k, n in self.plan.items()):
            return self.percent
        remaining = sum(n * self.rates[k] for k, n in self.plan.items() if n)
        elapsed = now - self.start
        if elapsed > 0:
            self.percent = max(self.percent, min(99, int(100 * elapsed / (elapsed + remaining))))
        return self.percent

    def save(self):
        if self.path:
            try:
                write_json(self.path, self.rates)
            except OSError:
                pass
