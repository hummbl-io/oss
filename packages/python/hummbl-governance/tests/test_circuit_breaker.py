# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Tests for hummbl_governance.circuit_breaker."""

import contextlib
import threading
import time

import pytest
from hummbl_governance.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerOpen,
    CircuitBreakerState,
)


def _failing_fn():
    raise RuntimeError("service down")


def _wait_for_state(cb, expected_state, timeout=0.25, interval=0.005):
    """Wait until circuit breaker enters *expected_state* within *timeout* seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cb.state == expected_state:
            return
        time.sleep(interval)
    pytest.fail(f"Timeout waiting for state {expected_state.name}")


class TestCircuitBreakerBasic:
    def test_starts_closed(self):
        cb = CircuitBreaker()
        assert cb.state == CircuitBreakerState.CLOSED

    def test_successful_call(self):
        cb = CircuitBreaker()
        result = cb.call(lambda: 42)
        assert result == 42
        assert cb.success_count == 1
        assert cb.failure_count == 0

    def test_call_with_args(self):
        cb = CircuitBreaker()
        result = cb.call(lambda x, y: x + y, 3, 4)
        assert result == 7

    def test_call_with_kwargs(self):
        cb = CircuitBreaker()
        result = cb.call(lambda x, y=10: x + y, 5, y=20)
        assert result == 25

    def test_invalid_threshold(self):
        with pytest.raises(ValueError):
            CircuitBreaker(failure_threshold=0)

    def test_invalid_timeout(self):
        with pytest.raises(ValueError):
            CircuitBreaker(recovery_timeout=-1)


class TestStateTransitions:
    def test_trips_after_threshold(self):
        cb = CircuitBreaker(failure_threshold=3)
        for _ in range(3):
            with pytest.raises(RuntimeError):
                cb.call(_failing_fn)
        assert cb.state == CircuitBreakerState.OPEN

    def test_open_rejects_calls(self):
        cb = CircuitBreaker(failure_threshold=1)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        with pytest.raises(CircuitBreakerOpen):
            cb.call(lambda: 42)

    def test_half_open_after_timeout(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        assert cb.state == CircuitBreakerState.OPEN
        _wait_for_state(cb, CircuitBreakerState.HALF_OPEN)

    def test_half_open_success_closes(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        _wait_for_state(cb, CircuitBreakerState.HALF_OPEN)
        result = cb.call(lambda: "recovered")
        assert result == "recovered"
        assert cb.state == CircuitBreakerState.CLOSED

    def test_half_open_failure_reopens(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        _wait_for_state(cb, CircuitBreakerState.HALF_OPEN)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        assert cb.state == CircuitBreakerState.OPEN

    def test_reset(self):
        cb = CircuitBreaker(failure_threshold=1)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        assert cb.state == CircuitBreakerState.OPEN
        cb.reset()
        assert cb.state == CircuitBreakerState.CLOSED
        assert cb.failure_count == 0
        assert cb.success_count == 0

    def test_success_resets_failure_count(self):
        cb = CircuitBreaker(failure_threshold=3)
        for _ in range(2):
            with pytest.raises(RuntimeError):
                cb.call(_failing_fn)
        assert cb.failure_count == 2
        cb.call(lambda: "ok")
        assert cb.failure_count == 0


class TestStateChangeCallback:
    def test_callback_on_open(self):
        transitions = []
        cb = CircuitBreaker(
            failure_threshold=1,
            on_state_change=lambda old, new: transitions.append((old, new)),
        )
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        assert len(transitions) == 1
        assert transitions[0] == (CircuitBreakerState.CLOSED, CircuitBreakerState.OPEN)

    def test_callback_error_swallowed(self):
        def bad_callback(old, new):
            raise RuntimeError("callback error")

        cb = CircuitBreaker(failure_threshold=1, on_state_change=bad_callback)
        with pytest.raises(RuntimeError, match="service down"):
            cb.call(_failing_fn)
        assert cb.state == CircuitBreakerState.OPEN

    def test_callback_on_reset(self):
        transitions = []
        cb = CircuitBreaker(
            failure_threshold=1,
            on_state_change=lambda old, new: transitions.append((old, new)),
        )
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        transitions.clear()
        cb.reset()
        assert (CircuitBreakerState.OPEN, CircuitBreakerState.CLOSED) in transitions


class TestCircuitBreakerOpenException:
    def test_attributes(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=30.0)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        with pytest.raises(CircuitBreakerOpen) as exc_info:
            cb.call(lambda: 42)
        assert exc_info.value.failure_count == 1
        assert exc_info.value.recovery_timeout == 30.0
        assert exc_info.value.last_failure_time is not None


class TestHalfOpenProbeCleanup:
    """Tests that half-open probe flag is cleaned up on BaseException."""

    def test_keyboard_interrupt_clears_probe_flag(self):
        """KeyboardInterrupt during half-open probe must not leave flag stuck."""
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01)

        # Trip the breaker
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        assert cb.state == CircuitBreakerState.OPEN

        # Wait for half-open
        _wait_for_state(cb, CircuitBreakerState.HALF_OPEN)

        # Simulate KeyboardInterrupt during probe
        def raise_keyboard():
            raise KeyboardInterrupt("ctrl-c")

        with pytest.raises(KeyboardInterrupt):
            cb.call(raise_keyboard)

        # The probe flag should be cleared so a subsequent probe can proceed
        # The breaker should still be in a state that allows a retry
        result = cb.call(lambda: "recovered")
        assert result == "recovered"
        assert cb.state == CircuitBreakerState.CLOSED


class TestResultsFromAnEarlierPeriod:
    """A call can finish after the breaker has moved on. Its result must not count."""

    def setup_method(self):
        self.cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.0)

    def _start(self, outcome=None):
        """Start a call on another thread; return a function that lets it finish."""
        started, finish = threading.Event(), threading.Event()

        def slow():
            started.set()
            assert finish.wait(5)
            if outcome is not None:
                raise outcome

        def run():
            with contextlib.suppress(BaseException):
                self.cb.call(slow)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        assert started.wait(5)

        def end():
            finish.set()
            thread.join(5)
            assert not thread.is_alive()

        return end

    def _trip(self):
        with pytest.raises(RuntimeError):
            self.cb.call(_failing_fn)

    @pytest.mark.parametrize("outcome", [None, RuntimeError("late"), KeyboardInterrupt()])
    def test_old_call_does_not_answer_for_the_probe(self, outcome):
        end_old = self._start(outcome)
        self._trip()
        end_probe = self._start(RuntimeError("still down"))
        end_old()
        assert self.cb.state == CircuitBreakerState.HALF_OPEN
        with pytest.raises(CircuitBreakerOpen):
            self.cb.call(lambda: "must wait for the probe")
        self.cb._recovery_timeout = 60.0
        end_probe()
        assert self.cb.state == CircuitBreakerState.OPEN

    def test_late_failure_does_not_delay_recovery(self):
        end_old = self._start(RuntimeError("late"))
        self._trip()
        tripped_at = self.cb.last_failure_time
        end_old()
        assert self.cb.last_failure_time == tripped_at
        assert self.cb.failure_count == 1

    def test_late_failure_does_not_trip_a_recovered_breaker(self):
        end_old = self._start(RuntimeError("late"))
        self._trip()
        self.cb.call(lambda: "recovered")
        end_old()
        assert self.cb.state == CircuitBreakerState.CLOSED

    def test_call_from_before_a_reset_is_ignored(self):
        end_old = self._start(RuntimeError("late"))
        self.cb.reset()
        end_old()
        assert self.cb.state == CircuitBreakerState.CLOSED
        assert self.cb.failure_count == 0

    def test_calls_in_the_same_period_still_count(self):
        end = self._start(RuntimeError("down"))
        self.cb._recovery_timeout = 60.0
        end()
        assert self.cb.state == CircuitBreakerState.OPEN


class TestCallbackUsesTheBreaker:
    """The callback for the move to HALF_OPEN runs before the probe, on the same thread."""

    def _breaker(self, action):
        """A tripped breaker whose callback runs *action* once, on the move to HALF_OPEN."""
        pending = [action]

        def on_change(_old, new):
            if new == CircuitBreakerState.HALF_OPEN and pending:
                pending.pop()(cb)

        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.0, on_state_change=on_change)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        return cb

    def test_reset_in_callback_does_not_block_later_probes(self):
        cb = self._breaker(lambda breaker: breaker.reset())
        assert cb.call(lambda: "first") == "first"
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        assert cb.call(lambda: "probe") == "probe"
        assert cb.state == CircuitBreakerState.CLOSED

    def test_failed_probe_in_callback_keeps_the_breaker_open(self):
        def probe(breaker):
            with pytest.raises(RuntimeError):
                breaker.call(_failing_fn)

        cb = self._breaker(probe)
        ran = []
        with pytest.raises(CircuitBreakerOpen):
            cb.call(ran.append, 1)
        assert not ran
        assert cb.call(lambda: "next probe") == "next probe"


class TestReportedState:
    def test_a_breaker_without_calls_is_not_in_use(self):
        cb = CircuitBreaker()
        assert cb.reported_state == "NOT_IN_USE"
        assert cb.state == CircuitBreakerState.CLOSED

    def test_one_success_or_one_failure_puts_it_in_use(self):
        good, bad = CircuitBreaker(), CircuitBreaker()
        good.call(lambda: None)
        with pytest.raises(RuntimeError):
            bad.call(_failing_fn)
        assert good.reported_state == bad.reported_state == "CLOSED"

    def test_it_follows_the_real_state_until_reset(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        assert cb.reported_state == "HALF_OPEN"
        cb.call(lambda: None)
        assert cb.reported_state == "CLOSED"
        cb.reset()
        assert cb.reported_state == "NOT_IN_USE"

    def test_an_open_breaker_is_open(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=60)
        with pytest.raises(RuntimeError):
            cb.call(_failing_fn)
        assert cb.reported_state == "OPEN"
