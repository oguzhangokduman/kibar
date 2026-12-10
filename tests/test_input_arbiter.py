"""Input arbiter: agent input waits for a gap in the human's own mouse/keyboard input.

Stdlib + pytest only; the Win32 probe is replaced by a scripted fake.
"""

from __future__ import annotations

import json

import pytest
from kibar import input_arbiter as ia


@pytest.fixture(autouse=True)
def _reset():
    ia._CACHE.update(at=-1e9, value=None)
    yield
    ia._CACHE.update(at=-1e9, value=None)


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _probe(states):
    """Each call returns the next busy flag; the last state repeats."""
    seq = list(states)

    def probe():
        return seq.pop(0) if len(seq) > 1 else seq[0]
    return probe


def test_idle_user_costs_only_the_quiet_window():
    clock = _Clock()
    out = ia.wait_for_user_gap(quiet_ms=120, probe=_probe([False]), clock=clock, sleep=clock.sleep)
    assert out["timed_out"] is False and 120 <= out["waited_ms"] < 200


def test_zero_quiet_runs_immediately():
    clock = _Clock()
    out = ia.wait_for_user_gap(quiet_ms=0, probe=_probe([False]), clock=clock, sleep=clock.sleep)
    assert out == {"waited_ms": 0, "timed_out": False}


def test_waits_while_mouse_button_held_then_runs_in_gap():
    clock = _Clock()
    states = [True] * 20 + [False]
    out = ia.wait_for_user_gap(quiet_ms=150, probe=_probe(states), clock=clock, sleep=clock.sleep)
    assert out["timed_out"] is False
    assert out["waited_ms"] >= 300 + 150  # held for 20 polls x 15 ms, then a full quiet window


def test_a_keystroke_inside_the_quiet_window_restarts_it():
    clock = _Clock()
    states = [False] * 5 + [True] + [False]
    out = ia.wait_for_user_gap(quiet_ms=150, probe=_probe(states), clock=clock, sleep=clock.sleep)
    assert out["waited_ms"] >= 5 * 15 + 150


def test_gives_up_after_max_wait_and_says_so():
    clock = _Clock()
    out = ia.wait_for_user_gap(max_wait_s=1.0, probe=_probe([True]), clock=clock, sleep=clock.sleep)
    assert out["timed_out"] is True and out["waited_ms"] >= 1000


def test_probe_failure_never_blocks():
    def boom():
        raise OSError("no desktop")
    out = ia.wait_for_user_gap(probe=boom)
    assert out["timed_out"] is False and out.get("probe_error") is True


@pytest.mark.parametrize("raw,enabled", [(False, False), ({"enabled": False}, False), ({"enabled": True}, True)])
def test_settings_config(raw, enabled):
    s = ia.settings({"input_arbiter": raw})
    assert s["enabled"] is enabled


def test_settings_numbers_and_bad_values():
    s = ia.settings({"input_arbiter": {"enabled": True, "quiet_ms": "80", "max_wait_s": "x"}})
    assert s["quiet_ms"] == 80 and s["max_wait_s"] == ia.DEFAULT_MAX_WAIT_S


