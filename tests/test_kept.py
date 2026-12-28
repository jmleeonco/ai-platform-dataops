"""D-DASH-SPEED: a slow value is shown at once with its time and renewed in the background, one refresh at a time."""
import threading
import time

import pytest

from dataops.kept import Kept


def _wait(cond, s=5.0):
    end = time.monotonic() + s
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


class Source:
    """compute() that blocks until released and counts its calls."""

    def __init__(self):
        self.n, self.now, self.most, self.go = 0, 0, 0, threading.Event()
        self.go.set()

    def __call__(self):
        self.n += 1
        n = self.n
        self.now += 1
        self.most = max(self.most, self.now)
        assert self.go.wait(5)
        self.now -= 1
        return n


def test_an_old_value_is_shown_at_once_and_renewed_by_one_refresh():
    src = Source()
    k = Kept(src, fresh_s=0)
    assert k.get()[0] == 1
    src.go.clear()
    assert [k.get()[0] for _ in range(20)] == [1] * 20          # nobody waits for the refresh
    _wait(lambda: src.n == 2)
    assert src.most == 1
    src.go.set()
    _wait(lambda: k._hit[0] >= 2 and not k._running)
    assert src.most == 1 and src.n <= 3                         # twenty requests: one refresh, at most one more


def test_a_refresh_asked_for_during_a_refresh_is_not_lost():
    src = Source()
    k = Kept(src, fresh_s=1000)
    k.get()
    src.go.clear()
    k.refresh()
    _wait(lambda: src.n == 2)
    k.refresh()                                                 # a job ended while the count was running
    src.go.set()
    _wait(lambda: not k._running)
    assert src.n == 3 and k.get()[0] == 3


def test_first_callers_share_one_computation():
    src, got = Source(), []
    k = Kept(src)
    src.go.clear()
    ts = [threading.Thread(target=lambda: got.append(k.get()[0])) for _ in range(5)]
    [t.start() for t in ts]
    _wait(lambda: src.n == 1)
    src.go.set()
    [t.join(5) for t in ts]
    assert got == [1] * 5 and src.n == 1


def test_a_write_during_a_refresh_does_not_bring_the_old_value_back():
    src = Source()
    k = Kept(src, fresh_s=1000)
    k.get()
    src.go.clear()
    k.refresh()
    _wait(lambda: src.n == 2)
    k.clear()                                                   # the write: what is being read now may be old
    src.go.set()
    _wait(lambda: not k._running)
    assert k._hit is None and k.get()[0] == 3


def test_a_quick_value_is_always_live():
    src = Source()
    k = Kept(src, fresh_s=1000, quick_s=0.5)
    assert [k.get()[0] for _ in range(3)] == [1, 2, 3]


def test_kept_across_a_restart_and_a_failed_refresh(tmp_path, capfd):
    k = Kept(lambda: {"n": 1}, store=tmp_path / "v.json")
    at = k.get()[1]

    def broken():
        raise RuntimeError("DB down")
    again = Kept(broken, store=tmp_path / "v.json")
    assert again.get() == ({"n": 1}, at)                        # shown at once, with its own time
    _wait(lambda: not again._running)
    assert again.get()[0] == {"n": 1} and "DB down" in capfd.readouterr().err
    (tmp_path / "v.json").write_text("{broken")
    with pytest.raises(RuntimeError):
        Kept(broken, store=tmp_path / "v.json").get()
