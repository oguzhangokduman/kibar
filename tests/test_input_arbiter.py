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


def test_missing_probe_is_not_an_observed_gap(monkeypatch):
    monkeypatch.setattr(ia, "_windows_probe", lambda: None)
    assert ia.wait_for_user_gap().get("probe_error") is True


@pytest.mark.parametrize("busy,valid,expected", [
    (True, True, []),
    (False, False, ["target"]),
    (False, True, ["target", "fence", "click"]),
])
def test_guarded_click_order(monkeypatch, busy, valid, expected):
    events = []
    monkeypatch.setattr(ia, "cached_settings", lambda: {"enabled": True, "quiet_ms": 0, "max_wait_s": 0})
    monkeypatch.setattr(ia, "_windows_probe", lambda: lambda: busy)
    sent = ia.guarded_click(revalidate=lambda: events.append("target") or valid,
                            fence=lambda: events.append("fence"), click=lambda: events.append("click"))
    assert events == expected
    assert sent is (not busy and valid)


@pytest.mark.parametrize("decision", [None, {"timed_out": False, "probe_error": True}, {}])
def test_guarded_click_requires_positive_gap(monkeypatch, decision):
    monkeypatch.setattr(ia, "arbitrate", lambda action: decision)
    assert not ia.guarded_click(revalidate=lambda: True, fence=lambda: None, click=pytest.fail)


def test_guarded_click_respects_lease_refusal(monkeypatch):
    monkeypatch.setattr(ia, "arbitrate", lambda action: {"timed_out": False})
    assert not ia.guarded_click(revalidate=lambda: True, fence=lambda: False, click=pytest.fail)

    def expired():
        raise PermissionError("expired")

    with pytest.raises(PermissionError, match="expired"):
        ia.guarded_click(revalidate=lambda: True, fence=expired, click=pytest.fail)


def test_late_poll_cannot_turn_timeout_into_success():
    clock = _Clock()
    result = ia.wait_for_user_gap(quiet_ms=120, max_wait_s=0.1, probe=lambda: False,
                                  clock=clock, sleep=lambda _: clock.sleep(0.2))
    assert result["timed_out"] is True


def test_guarded_click_propagates_click_exception_once(monkeypatch):
    monkeypatch.setattr(ia, "arbitrate", lambda action: {"timed_out": False})
    calls = 0

    def boom():
        nonlocal calls
        calls += 1
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        ia.guarded_click(revalidate=lambda: True, fence=lambda: True, click=boom)

    assert calls == 1


@pytest.mark.parametrize("limit", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_deadline_never_enters_poll_loop(limit):
    with pytest.raises(ValueError, match="max_wait_s"):
        ia.wait_for_user_gap(max_wait_s=limit, probe=lambda: True, clock=_Clock(),
                             sleep=lambda _: pytest.fail("invalid deadline entered polling loop"))


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", 10**400])
def test_bad_config_deadline_keeps_default(bad):
    cfg = ia.settings({"input_arbiter": {"max_wait_s": bad}})
    assert cfg["max_wait_s"] == ia.DEFAULT_MAX_WAIT_S


@pytest.mark.parametrize("vk", [0xAD, 0xB3, 0xAC, 0xB4, 0x01, 0x10, 0x41, 0xE2])
def test_media_filter_is_opt_in_and_narrow(monkeypatch, vk):
    import ctypes
    from types import SimpleNamespace

    def fake_state(key):
        return -32768 if key == vk else 0

    monkeypatch.setattr(ia.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=SimpleNamespace(
        GetAsyncKeyState=fake_state)), raising=False)
    default = ia._windows_probe()
    filtered = ia._windows_probe(ignore_media_keys=True)
    assert default is not None and default()
    assert filtered is not None and filtered() is (not 0xAD <= vk <= 0xB3)


@pytest.mark.parametrize("flag,expected", [(True, True), (False, False), ("false", False)])
def test_media_config_requires_explicit_true(monkeypatch, flag, expected):
    cfg = ia.settings({"input_arbiter": {"enabled": True, "quiet_ms": 0, "max_wait_s": 0,
                                          "ignore_media_keys": flag}})
    monkeypatch.setattr(ia, "cached_settings", lambda: cfg)
    monkeypatch.setattr(ia, "_windows_probe", lambda **kw: lambda: not kw.get("ignore_media_keys"))
    assert ia.guarded_click(revalidate=lambda: True, fence=lambda: None, click=lambda: None) is expected


