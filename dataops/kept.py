"""A slow value the web keeps: the last one is shown at once with the time it was taken, and renewed in the background,
one refresh at a time (D-DASH-SPEED, 2026-12-28: counting 1.8 million transfer rows held every page for seconds)."""
from __future__ import annotations

import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from .util import read_json, write_json


class Kept:
    """`compute()` -> value. get() returns (value, taken_at):
    - no value yet, or cleared by a write: computed now; other callers wait for that one computation;
    - the last computation took under `quick_s`: computed now, so a small DB is always read live;
    - older than `fresh_s`: the kept value, and a refresh in the background.
    With `store` (a JSON file, for JSON values only) the last value also survives a restart."""

    def __init__(self, compute, fresh_s: float = 30.0, quick_s: float = 0.0, store: Path | None = None):
        self.compute, self.fresh_s, self.quick_s, self.store = compute, fresh_s, quick_s, store
        self._run = threading.Lock()            # held by the one computation
        self._lock = threading.Lock()           # guards the fields below
        self._hit = None                        # (value, taken_at, monotonic time of it, seconds it took)
        self._gen, self._wanted, self._running = 0, False, False
        if store is not None:
            try:
                s = read_json(store)
                if s:
                    self._hit = (s["value"], s["at"], float("-inf"), s["took"])
            except (OSError, ValueError, KeyError, TypeError):
                pass

    def _compute(self, compute=None):
        """Under _run: compute and keep, unless a write cleared the value meanwhile."""
        with self._lock:
            gen = self._gen
        at, t = datetime.now().astimezone().isoformat(timespec="seconds"), time.monotonic()
        value = (compute or self.compute)()
        hit = (value, at, t, time.monotonic() - t)
        with self._lock:
            keep = gen == self._gen
            if keep:
                self._hit = hit
        if keep and self.store is not None:
            try:
                write_json(self.store, {"value": value, "at": at, "took": hit[3]})
            except OSError:
                pass                            # only a head start after a restart
        return hit

    def get(self, compute=None) -> tuple[object, str]:
        """`compute`: how to compute it now, with the caller's own connection."""
        hit, asked = self._hit, time.monotonic()
        if hit is None or hit[3] < self.quick_s:
            with self._run:
                hit = self._hit
                # the computation we waited for will do, except where the value is to be read live
                if hit is None or (hit[3] < self.quick_s and hit[2] < asked):
                    hit = self._compute(compute)
        elif asked - hit[2] >= self.fresh_s:
            self.refresh()
        return hit[0], hit[1]

    def refresh(self) -> None:
        """Renew it in the background; asked for during a refresh, one more follows (it may have read too early)."""
        with self._lock:
            self._wanted = True
            if self._running:
                return
            self._running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while True:
            with self._lock:
                if not self._wanted:
                    self._running = False
                    return
                self._wanted = False
            try:
                with self._run:
                    self._compute()
            except Exception as e:  # noqa: BLE001 - the old value stays, with its time; the next request tries again
                print(f"[kept] refresh failed: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def age(self) -> float:
        return float("inf") if self._hit is None else time.monotonic() - self._hit[2]

    def clear(self) -> None:
        with self._lock:
            self._gen += 1
            self._hit = None
