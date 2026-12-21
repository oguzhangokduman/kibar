"""SIMULATION: Terminal-only demo of kibar.input_arbiter.guarded_click.

Uses the real ``guarded_click`` and ``wait_for_user_gap`` functions with a
fake clock, fake sleep, synthetic input probe, and in-memory settings.
No real keyboard/mouse input, screen state, window handles, or config files
are accessed.

Run from the repository root:
    python -m tools.demo_guarded_click
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable
from unittest import mock

from kibar import input_arbiter

SIM_QUIET_MS = 120
SIM_MAX_WAIT_S = 0.5

_REAL_WAIT_FOR_USER_GAP = input_arbiter.wait_for_user_gap


class FakeClock:
    """Deterministic monotonic clock advanced only by fake sleep calls."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    probe_busy: bool
    target_valid: bool
    lease_allowed: bool = True


def run_scenario(scenario: Scenario) -> dict[str, Any]:
    """Execute one simulated guarded_click call with fake time and probes."""
    clock = FakeClock()
    events: list[str] = []
    probe_calls = 0
    gap_result: dict[str, Any] = {}

    def fake_probe() -> bool:
        nonlocal probe_calls
        probe_calls += 1
        return scenario.probe_busy

    def fake_wait_for_user_gap(
        *,
        quiet_ms: int = input_arbiter.DEFAULT_QUIET_MS,
        max_wait_s: float = input_arbiter.DEFAULT_MAX_WAIT_S,
        probe: Callable[[], bool] | None = None,
        clock_fn: Callable[[], float] = clock,
        sleep_fn: Callable[[float], None] = clock.sleep,
        ignore_media_keys: bool = False,
    ) -> dict[str, Any]:
        nonlocal gap_result
        gap_result = _REAL_WAIT_FOR_USER_GAP(
            quiet_ms=quiet_ms,
            max_wait_s=max_wait_s,
            probe=fake_probe,
            clock=clock_fn,
            sleep=sleep_fn,
            ignore_media_keys=ignore_media_keys,
        )
        return gap_result

    def revalidate() -> bool:
        events.append(f"revalidate->{scenario.target_valid}")
        return scenario.target_valid

    def fence() -> bool:
        events.append(f"fence->{scenario.lease_allowed}")
        return scenario.lease_allowed

    def click() -> None:
        events.append("click->dispatched")

    sim_settings = {
        "enabled": True,
        "quiet_ms": SIM_QUIET_MS,
        "max_wait_s": SIM_MAX_WAIT_S,
    }

    with (
        mock.patch.object(input_arbiter, "cached_settings", return_value=sim_settings),
        mock.patch.object(input_arbiter, "wait_for_user_gap", side_effect=fake_wait_for_user_gap),
    ):
        dispatched = input_arbiter.guarded_click(
            revalidate=revalidate,
            fence=fence,
            click=click,
        )

    return {
        "name": scenario.name,
        "description": scenario.description,
        "dispatched": dispatched,
        "gap": gap_result,
        "probe_calls": probe_calls,
        "events": events,
    }


def main() -> int:
    scenarios = (
        Scenario(
            name="held",
            description="synthetic input stays held until max_wait_s",
            probe_busy=True,
            target_valid=True,
        ),
        Scenario(
            name="idle",
            description="synthetic input stays idle; target unchanged",
            probe_busy=False,
            target_valid=True,
        ),
        Scenario(
            name="target_changed",
            description="synthetic input stays idle; target changed before click",
            probe_busy=False,
            target_valid=False,
        ),
    )

    print("=== SIMULATION: kibar.input_arbiter.guarded_click demo ===")
    print("Fake clock, fake sleep, synthetic probe, in-memory settings only.")
    print("No real input, screen, window, or config access.")
    print(f"Parameters: quiet_ms={SIM_QUIET_MS}, max_wait_s={SIM_MAX_WAIT_S}")
    print()

    for scenario in scenarios:
        result = run_scenario(scenario)
        gap = result["gap"]
        outcome = "DISPATCHED" if result["dispatched"] else "SKIPPED"
        events_text = ", ".join(result["events"]) if result["events"] else "(none)"
        print(f"[{result['name']}] {result['description']}")
        print(
            f"  gap: waited_ms={gap.get('waited_ms')}, "
            f"timed_out={gap.get('timed_out')}, "
            f"probe_calls={result['probe_calls']}"
        )
        print(f"  callbacks: {events_text}")
        print(f"  result: {outcome} (guarded_click returned {result['dispatched']})")
        print()

    print("=== END SIMULATION ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
