# Kibar

**Polite computer use for Windows.** Let an AI agent drive desktop apps while you keep working on the same PC: no stolen focus, no taskbar popping up, no fighting over the mouse.

Kibar (Turkish for *polite*) is a set of small, dependency-free pieces that sit next to a computer-use driver. It was built and tested with [Hermes Agent](https://github.com/NousResearch/hermes-agent) + [cua-driver](https://github.com/trycua/cua). It works on Windows Home. You don't need Remote Desktop, a VM or a second account.

## The problem

On one Windows desktop the agent and the human share a single pointer/keyboard pipeline and a single foreground window:

- **Apps try to come to the front.** Chromium/Electron apps (Claude, Edge, Obsidian, ChatGPT, ...) try to bring themselves to the front when an agent clicks them in the background. Windows refuses because you are busy elsewhere, and flashes the app's taskbar button instead. An auto-hide taskbar slides up and can stay stuck open until you click that app.
- **Agent input gets lost while you hold a button.** While you hold a mouse button (selecting text, dragging), the agent's synthetic clicks, drags and scrolls are dropped or land mid-gesture.
- **`ForegroundLockTimeout=0` is not a fix.** It hides the flash, but then the app grabs focus and keeps it.

## What Kibar does

| Piece | What it does |
|---|---|
| `kibar/flash_guard.py` | **Pre-emptive hide.** Before each agent input, the driver tells the guard which window it is about to drive. The guard removes that window's taskbar button with `ITaskbarList::DeleteTab`. Pinned icons stay; only the "running" underline goes. A denied self-activation on a window with no button never moves the taskbar. The button comes back after 30 s without agent input, or as soon as you switch to that window yourself. Flashes on other windows are stopped and their "needs attention" state cleared. The guard never moves focus. |
| `kibar/input_arbiter.py` | **Input arbiter.** Before each agent input action, it waits for a 120 ms gap in *your* held mouse buttons and keys. It waits at most 8 s, then acts anyway and tells the model. Mouse moves do not count. It optionally logs every decision for timing analysis. It also contains `notify_focus_guard(hwnd)`, the client side of the pre-emptive hide. |
| `tools/prompter.py` | Test helper. It shows a no-focus, always-on-top instruction window on your second monitor and logs your real held keys/buttons with timestamps. Use it to line up agent input against your own. |
| `tools/demo_hide_tab.py` | Demo of the pre-emptive hide using synthetic flashes. |

### Measured

These measurements used an auto-hide taskbar, Windows Home and cua-driver 0.52.0. The taskbar position was sampled every 2 ms.

- **Flash with the button visible:** the taskbar starts sliding up after ~35 ms, is fully up at ~220 ms and hides again at ~1.15 s. Clearing the flash instantly after the event does **not** shorten this, because the shell has already started its animation.
- **Flash with the button removed beforehand:** the taskbar doesn't move at all (0 px). This held in 6 of 6 synthetic flashes and in live runs with real background clicks on Claude Desktop.
- **Input arbiter:** in live joint tests with a person working in Obsidian, agent clicks were held while they held a selection (up to 6.4 s) and released 120–135 ms after they let go.

## Install

1. Run the guard at login (no dependencies besides Python on Windows):

   ```powershell
   pyw -3 path\to\kibar\flash_guard.py %LOCALAPPDATA%\kibar\flash_guard.log
   ```

   Add the same command to `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`.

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

## Notes

- Not a security sandbox. Everything runs as your user.
- If the guard is killed while a button is hidden, it restores it the next time it starts (`flash_guard_hidden.txt` next to the log).
- If an app flashes on its own, for example when its own task finishes, and the agent is not driving it, the taskbar still shows that flash. This is intended.
- Planned: semantic-first routing (UI Automation before synthetic input), and an optional hidden desktop for long tasks.

## License

MIT
