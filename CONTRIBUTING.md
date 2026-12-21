# Contributing to Kibar

Start with the smallest example that shows the problem. For a click that lands late, tell us what changed between selection and dispatch. For a taskbar flash, report focus and taskbar movement separately.

## Local checks

From a Windows checkout, in a virtual environment:

```powershell
python -m pip install pytest
python -B -m pytest -p no:cacheprovider -q tests
python -m tools.demo_guarded_click
```

The demo uses simulated input. Prefer fake clocks, probes and dispatch callbacks in tests. A stale target or a timeout should never send a click. Keep tests independent of a real desktop session.

## Pull requests

Search existing issues first. Keep the change focused and explain which behavior the test covers. Include the Windows and Python versions you actually tested. If a live check is necessary, use a disposable window with synthetic data, never a personal desktop recording. See [SECURITY.md](SECURITY.md) for sensitive reports.
