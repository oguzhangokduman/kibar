# Kibar

**Polite computer use for Windows.** Kibar helps a desktop agent wait while you type or drag, then check that its target is still valid before clicking. It also helps prevent taskbar flashes during background input.

## Two Windows demos

**Keep the taskbar down.** A test window requested the same Windows taskbar flash four times, in direct / protected / protected / direct order. On this PC the secondary auto-hide taskbar rose 38 px in both direct trials and 0 px in both trials with Kibar pre-hiding the button. The foreground window stayed the same in both modes. The replay shows measured positions, not desktop footage.

![Measured taskbar movement in two paired trials](docs/media/Kibar-Taskbar-Windows.gif)

**Skip a stale click.** Two WinForms test windows start with the same selection. A script changes it before dispatch. The direct button action archives the wrong item; the guarded version uses a driver-supplied target check to skip it. A new request succeeds after reselection. Only test data is shown.

![Archive button with and without target revalidation](docs/media/Kibar-WinForms-demo.gif)

### What happened with a real Windows driver?

In a [small WinForms comparison with cua-driver 0.52.0](docs/windows-uia-comparison.md), a script changed the selected item from A to B after the decision to click. Both direct clicks acted on B. With a driver-supplied selection check, Kibar skipped both changed selections. When A stayed selected, all four clicks reached A. This tests the wait-and-recheck pattern on one setup, not a guarantee against every race.

### Try it without controlling your desktop

From a source checkout, run `py -3 -m tools.demo_guarded_click`. No install or driver is required. This terminal simulation uses a fake clock and synthetic input with the real click guard.

| Scenario | Result |
| --- | --- |
| You keep holding a button | Skip after the timeout |
| Input is quiet and the target still matches | Dispatch once after 120 ms |
| The target changes while waiting | Skip before dispatch |

The demo runs from source, not the wheel. See [installation](#install) and [release notes](CHANGELOG.md).

Kibar (Turkish for *polite*) is a set of small components with a dependency-free core that sit next to a computer-use driver. It was built and tested with [Hermes Agent](https://github.com/NousResearch/hermes-agent) + [cua-driver](https://github.com/trycua/cua). It works on Windows Home. You don't need Remote Desktop, a VM or a second account.

## The problem

On one Windows desktop the agent and the human share a single pointer/keyboard pipeline and a single foreground window:

- **Apps try to come to the front.** Chromium/Electron apps (Claude, Edge, Obsidian, ChatGPT, ...) try to bring themselves to the front when an agent clicks them in the background. Windows refuses because you are busy elsewhere, and flashes the app's taskbar button instead. An auto-hide taskbar slides up and can stay stuck open until you click that app.
- **Agent input gets lost while you hold a button.** While you hold a mouse button (selecting text, dragging), the agent's synthetic clicks, drags and scrolls are dropped or land mid-gesture.
- **`ForegroundLockTimeout=0` is not a fix.** It hides the flash, but then the app grabs focus and keeps it.

## What Kibar does

| Piece | What it does |
|---|---|
| `kibar/flash_guard.py` | **Pre-emptive hide.** Before each agent input, the driver tells the guard which window it is about to drive. The guard removes that window's taskbar button with `ITaskbarList::DeleteTab`. Pinned icons stay; only the "running" underline goes. A denied self-activation on a window with no button never moves the taskbar. The button comes back after 30 s without agent input, or as soon as you switch to that window yourself. Flashes on other windows are stopped and their "needs attention" state cleared. The guard never moves focus. |
| `kibar/input_arbiter.py` | **Input arbiter.** Before each agent input action, it waits for a 120 ms gap in *your* held mouse buttons and keys. The default timeout is 8 s. `arbitrate()` reports the timeout to your driver; `guarded_click()` skips the click. Mouse moves do not count. It optionally logs every decision for timing analysis. It also contains `notify_focus_guard(hwnd)`, the client side of the pre-emptive hide. |
| `kibar/__main__.py` | Run `py -3 -m kibar --check` to probe for an input gap without clicking. |
| `kibar/uia_scroll.py` | Optional Windows UI Automation scrolling. Install from source with `py -3 -m pip install ".[uia]"`. |
| `tools/prompter.py` | Test helper. It shows a no-focus, always-on-top instruction window on your second monitor and logs your real held keys/buttons with timestamps. Use it to line up agent input against your own. |
| `tools/demo_hide_tab.py` | Demo of the pre-emptive hide using synthetic flashes. |

### Measured

These measurements used an auto-hide taskbar, Windows Home and cua-driver 0.52.0. The taskbar position was sampled every 2 ms.

- **Flash with the button visible:** the taskbar starts sliding up after ~35 ms, is fully up at ~220 ms and hides again at ~1.15 s. Clearing the flash instantly after the event does **not** shorten this, because the shell has already started its animation.
- **Flash with the button removed beforehand:** the taskbar doesn't move at all (0 px). This held in 6 of 6 synthetic flashes and in live runs with real background clicks on Claude Desktop.
- **Input arbiter:** in live joint tests with a person working in Obsidian, agent clicks were held while they held a selection (up to 6.4 s) and released 120–135 ms after they let go.

## Check before installing

From the repository root, run `py -3 -m kibar --check`. This checks the default
Windows input probe only. It does not click, log keys or start a driver. Output is
JSON with `status` and `waited_ms`. Exit codes: `0` (120 ms gap observed),
`1` (no gap within one second), `2` (probe unavailable or failed).
A busy result alone cannot distinguish real input from a stuck device state.

If the probe stays busy, compare `py -3 -m kibar --check --ignore-media-keys`.
This diagnostic excludes volume and playback keys only. A gap here does not prove
which device caused the signal. The default still checks these keys. In drivers
using Kibar's Hermes settings reader, `computer_use.input_arbiter.ignore_media_keys: true`
opts in to the same exclusion, including when those controls are intentionally held.

## Install

From the repository root: `py -3 -m pip install .` (Windows). Installation does not
start a background process, modify startup settings, or patch your driver.

1. Start the guard manually in PowerShell using the same Python environment:

   ```powershell
   New-Item -Force -ItemType Directory "$env:LOCALAPPDATA\kibar" | Out-Null
   pyw -3 -m kibar.flash_guard "$env:LOCALAPPDATA\kibar\flash_guard.log"
   ```

   - The guard only acts while a `cua-driver.exe` process is running.
   - Run it detached from any job object (for example `CREATE_BREAKAWAY_FROM_JOB`). Otherwise restarting the process that launched it kills the guard too.

2. Wire your computer-use tool. Right before every input action, send the target window to the guard:

   ```python
   from kibar.input_arbiter import arbitrate, notify_focus_guard
   arbitrate("click")                 # wait for a gap in the user's own input
   notify_focus_guard(target_hwnd)    # drop the target's taskbar button first
   driver.click(...)
   ```

   The protocol is one synchronous message. Send `SendMessageTimeout(FindWindow("FlashGuard"), WM_APP + 0x4B, hwnd, 0)`; it returns after the button is gone. If the guard is not running, it is a no-op.

### Optional: skip a background click instead of forcing it

`guarded_click` is an alternative to the unconditional click above. Bind the callbacks
in your driver to the same captured target:

```python
from kibar.input_arbiter import guarded_click

sent = guarded_click(revalidate=target_still_matches, fence=check_input_lease,
                     click=send_background_click)
```

A disabled arbiter, missing or failed probe, timeout or stale target skips dispatch.
The lease check runs last; return `False` or raise to refuse. Exceptions propagate.
`True` means the driver was called, not that the app received the click. Never
retry a skipped click unconditionally. This is not an atomic lock on human input.
Do not gate the release of a held key or button with this helper.

## Notes

- Keep diagnostic logs private. Flash guard logs can include window titles. `log_window_event()` writes titles and session labels under `%LOCALAPPDATA%\hermes\logs`. The optional prompter records held keys and buttons; do not run it while entering sensitive data.

- Not a security sandbox. Everything runs as your user.
- If the guard is killed while a button is hidden, it restores it the next time it starts (`flash_guard_hidden.txt` next to the log).
- If an app flashes on its own, for example when its own task finishes, and the agent is not driving it, the taskbar still shows that flash. This is intended.
- Planned: semantic-first routing (UI Automation before synthetic input), and an optional hidden desktop for long tasks.

## Contributing

[Run the tests and report a reproducible issue](CONTRIBUTING.md) · [Report a security concern](SECURITY.md)

## License

MIT
