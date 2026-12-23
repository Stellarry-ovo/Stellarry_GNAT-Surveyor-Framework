from threading import Event
from unittest.mock import Mock, patch

import pytest

from Stellarry_GNAT.framework.search.rate_limit import PlanetRateLimit
from Stellarry_GNAT.web.server_core import State


@pytest.fixture
def clock():
    with patch("Stellarry_GNAT.framework.search.rate_limit.time") as timer:
        timer.monotonic.return_value = 0.0
        def advance(seconds):
            timer.monotonic.return_value += seconds
        timer.sleep.side_effect = advance
        yield timer


def test_generation_counts_toward_wait(clock):
    limiter = PlanetRateLimit()
    clock.monotonic.return_value = 0.075
    assert limiter.consume(5, started=0)
    assert clock.monotonic() == pytest.approx(0.1)
    clock.monotonic.return_value = 1.5
    assert limiter.consume(5, started=0.1)
    assert clock.monotonic() == 1.5
    assert limiter.consume(5, started=1.5)
    assert clock.monotonic() == pytest.approx(1.6)


def test_timer_jitter_is_not_added_to_every_batch(clock):
    limiter = PlanetRateLimit()
    def delayed_wait(delay):
        clock.monotonic.return_value += delay + 0.009
    clock.sleep.side_effect = delayed_wait
    for _ in range(100):
        assert limiter.consume(5)
    assert clock.monotonic() == pytest.approx(10.009)


def test_adjacent_systems_share_budget_but_idle_resets_it(clock):
    limiter = PlanetRateLimit()
    clock.monotonic.return_value = .4
    limiter.consume(5, started=0)
    limiter.consume(5, started=.4)
    assert clock.monotonic() == pytest.approx(.4)
    limiter.consume(5, started=.4)
    assert clock.monotonic() == pytest.approx(.44)
    clock.monotonic.return_value = .8
    limiter.consume(5, started=.44)
    clock.monotonic.return_value = .9
    limiter.consume(5, started=.9)
    assert clock.monotonic() == pytest.approx(1.0)


def test_variable_work_retains_rolling_ceiling(clock):
    limiter = PlanetRateLimit()
    history = []
    for elapsed in [.42, .001, .008, .002, .011, .003, .006, .001, .002] * 20:
        started = clock.monotonic()
        clock.monotonic.return_value += elapsed
        limiter.consume(8, started=started)
        now = clock.monotonic()
        history.append(now)
        assert 8 * sum(t + 1 > now for t in history) <= 60
    assert len(history) * 8 / now <= 50.01


def test_rolling_second_holds_for_mixed_batches(clock):
    limiter = PlanetRateLimit(500)
    history = []
    peak = 0
    for count in [6, 2, 5, 4, 3, 6, 1, 2] * 30:
        assert limiter.consume(count)
        now = clock.monotonic()
        history.append((now, count))
        peak = max(peak, sum(n for t, n in history if t + 1 > now))
    assert 50 < peak <= 60
    assert sum(n for _, n in history) / now == pytest.approx(50)


def test_preflight_reserves_space_for_whole_system(clock):
    limiter = PlanetRateLimit()
    stop = Mock()
    stop.is_set.return_value = False
    stop.wait.side_effect = clock.sleep
    history = []
    for n in [4, 8, 8, 8, 8, 8, 8, 8] * 8:
        assert limiter.before_system(stop)
        now = clock.monotonic()
        limiter.system_returned(n)
        history.append((now, n))
        assert sum(size for t, size in history if t + 1 > now) <= 60
    assert history[7] == (0, 8)
    assert history[8][0] == 1
    assert clock.sleep.called
    with pytest.raises(ValueError):
        limiter.system_returned(9)


def test_stop_interrupts_preflight(clock):
    limiter = PlanetRateLimit()
    for _ in range(7):
        limiter.system_returned(8)
    stop = Mock()
    stop.is_set.return_value = False
    stop.wait.return_value = True
    assert not limiter.before_system(stop)
    stop.wait.assert_called_once_with(1.0)


def test_cancel_does_not_commit_batch(clock):
    limiter = PlanetRateLimit()
    stop = Event()
    stop.set()
    assert not limiter.consume(5, stop)
    assert limiter.consume(5)
    assert clock.monotonic() == pytest.approx(0.1)


def test_progress_omits_expensive_metadata_only_while_running():
    state = Mock()
    state.settings = {"galaxy": 1}
    state.secondary_progress = {}
    state.scanner.state.snapshot.return_value = {"running": True, "error": ""}
    state.scanner._writer_thread = None
    state.calibration_status = {}
    state.framework.list.return_value = []
    state.framework.load_warnings = []
    state.secondary_filters.return_value = []
    progress = State.meta(state, progress=True)
    assert progress["scan"]["running"]
    state.session.available_processes.assert_not_called()
    state.session.feature_status.assert_not_called()
    state.secondary_filters.assert_not_called()
    state.scanner.state.snapshot.return_value = {"running": False, "error": ""}
    assert "runtime_features" in State.meta(state, progress=True)
