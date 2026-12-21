# Changelog

## [0.1.0] - 2026-12-21

First packaged release for Windows. The optional `uia` extra provides `comtypes` for background scrolling.

### Added

- **Terminal simulation**: `py -3 -m tools.demo_guarded_click` demonstrates held input, idle input and a changed target from a source checkout. No real click is sent.

- **Packaging and installation (`pyproject.toml`, `.gitignore`)**: Added dependency-free setuptools metadata targeting Windows (`requires-python = ">=3.9"`, MIT license, `Development Status :: 3 - Alpha`). Install locally from the repository root with `py -3 -m pip install .`. Installation does not start background processes, alter startup settings, or patch any driver. Start the guard manually with `pyw -3 -m kibar.flash_guard "$env:LOCALAPPDATA\kibar\flash_guard.log"`.
- **Read-only probe diagnostic (`kibar/__main__.py`)**: Added `py -3 -m kibar --check` to check the default Windows input probe for a 120 ms gap within 1 s without clicking, logging keys, or starting a driver. Emits JSON (`status`, `waited_ms`) with exit codes `0` (`gap`), `1` (`busy`), and `2` (`unavailable`).
- **Opt-in media key filtering (`kibar/input_arbiter.py`, `kibar/__main__.py`)**: Added opt-in exclusion of volume and playback virtual keys (`0xAD`-`0xB3`) only via `--ignore-media-keys` on `--check`, `wait_for_user_gap(..., ignore_media_keys=True)`, or explicit `computer_use.input_arbiter.ignore_media_keys: true` in Hermes config. Default behavior continues to check those keys; browser, launch, and typing keys remain checked.
- **`guarded_click` helper (`kibar/input_arbiter.py`)**: Added `guarded_click(*, revalidate, fence, click) -> bool` as an optional alternative to unconditional clicks. Requires an observed gap from `arbitrate("click")` (skips if disabled, timed out, or `probe_error`), checks `revalidate()`, then calls `fence()` last (return `False` or raise to refuse). Exceptions propagate; `True` means `click()` was dispatched, not that the target app received it. Bind all callbacks to the same target, never unconditionally retry a skipped click, and do not gate releasing held keys or buttons.
- **CI and tests (`.github/workflows/windows-tests.yml`, `tests/test_check.py`, `tests/test_input_arbiter.py`)**: Added a read-only GitHub Actions workflow running `pytest` on `windows-latest` for Python `3.11`, `3.12`, and `3.13` (on push/PR to `main` and `workflow_dispatch`), plus unit tests for `--check`, opt-in media filtering, `guarded_click`, probe errors, and deadline handling.

### Changed

- **Input arbiter hardening (`kibar/input_arbiter.py`)**: Missing probes now report `probe_error: True` instead of looking like an observed gap. `wait_for_user_gap()` rejects non-finite `max_wait_s` values with `ValueError`, `settings()` keeps `DEFAULT_MAX_WAIT_S` on non-finite or overflowing config values, and a late poll past the deadline cannot convert a timeout into success (except when `max_wait_s == 0` and `quiet_ms == 0`).

### Limitations

- Not a security sandbox; everything runs as the current user.
- `guarded_click` is not an atomic lock on human input, and `True` confirms dispatch only, not app-level delivery.
- A `busy` result from `--check` alone cannot distinguish real input from a stuck device state; a `gap` with `--ignore-media-keys` does not prove which device caused the signal.
- Opting into `ignore_media_keys` also ignores intentionally held volume and playback keys.
- `flash_guard` acts only while `cua-driver.exe` is running and must be launched detached (for example `CREATE_BREAKAWAY_FROM_JOB`) to survive launcher restarts.
- `pyproject.toml` declares Python `>=3.9` (classifiers through `3.14`), while the CI matrix currently covers `3.11`-`3.13`.
