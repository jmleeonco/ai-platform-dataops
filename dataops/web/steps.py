"""How long each step of a page or of a background refresh took; one log line when the whole was slow
(D-DASH-SPEED-2): `[slow] / 6.90 s: backups 3.10, run folders 2.20, ...`."""
from __future__ import annotations

import sys
import time

SLOW_S = 0.5


class Steps:
    def __init__(self, what: str, slow_s: float = SLOW_S):
        self.what, self.slow_s = what, slow_s
        self.start = self.last = time.monotonic()
        self.took: dict[str, float] = {}

    def done(self, name: str) -> None:
        """The time since the previous step goes to `name` (added up over a loop)."""
        now = time.monotonic()
        self.took[name] = self.took.get(name, 0.0) + now - self.last
        self.last = now

    def end(self) -> None:
        total = time.monotonic() - self.start
        if total >= self.slow_s:
            parts = ", ".join(f"{k} {v:.2f}" for k, v in sorted(self.took.items(), key=lambda x: -x[1]) if v >= 0.005)
            print(f"[slow] {time.strftime('%Y-%m-%dT%H:%M:%S')} {self.what} {total:.2f} s: {parts}",
                  file=sys.stderr, flush=True)
