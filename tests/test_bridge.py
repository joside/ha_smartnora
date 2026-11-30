"""Tests for the update-state rate limiter and error classification."""

from custom_components.smartnora import _is_auth_error, _is_permanent_error
from custom_components.smartnora.api import NoraError, NoraHttpError
from custom_components.smartnora.bridge import SlidingWindowLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_limiter_allows_twelve_per_minute():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(12, 60.0, clock)
    for _ in range(12):
        assert limiter.wait_time() == 0
        limiter.record()
        clock.now += 1
    # 13th within the window has to wait until the first tick leaves it (+0.5 s)
    assert limiter.wait_time() == 1000.0 + 60.0 - clock.now + 0.5


def test_limiter_frees_slots_after_window():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(2, 60.0, clock)
    limiter.record()
    limiter.record()
    assert limiter.wait_time() > 0
    clock.now += 60.0
    assert limiter.wait_time() == 0


def test_error_classification():
    assert _is_auth_error(NoraHttpError(401, ""))
    assert _is_auth_error(NoraHttpError(403, ""))
    assert _is_permanent_error(NoraHttpError(400, "must NOT have additional properties"))
    assert not _is_permanent_error(NoraHttpError(429, ""))
    assert not _is_permanent_error(NoraHttpError(503, ""))
    assert not _is_permanent_error(NoraError("network"))
