# Kibar

**Polite computer use for Windows.** Let an AI agent drive desktop apps while you keep working on the same PC — no stolen focus, no taskbar alerts, no fighting over the mouse.

Kibar (Turkish for *polite*) is a set of small, dependency-free pieces that sit next to a computer-use driver (built and tested with [Hermes Agent](https://github.com/NousResearch/hermes-agent) + [cua-driver](https://github.com/trycua/cua)). It works on Windows Home: no Remote Desktop, VM or second account needed.

## The problem

On one Windows desktop the agent and the human share a single pointer/keyboard pipeline and a single foreground window:

- Chromium/Electron apps (Claude, Edge, Obsidian, ChatGPT, ...) try to bring themselves to the front when an agent reads or drives them. Windows refuses because you are busy elsewhere and flashes the app's taskbar button instead. An auto-hide taskbar then stays stuck open until you click that app.
- While you hold a mouse button (selecting text, dragging), the agent's synthetic clicks, pen drags and scrolls are silently dropped.
- Setting `ForegroundLockTimeout=0` hides the flash, but then the app grabs focus and keeps it.

## What Kibar does

| Piece | What it does | Status |
|---|---|---|
| `flash_guard.py` | Listens for shell flash events while the agent driver runs, stops the flash and clears the leftover "needs attention" state (`ITaskbarList` DeleteTab/AddTab). Never moves focus. | Working, tested on Claude, Obsidian, ChatGPT, Antigravity, Edge |
| `input_arbiter.py` | Before each agent input action, waits for a short gap (120 ms) in *your* held buttons/keys, at most 8 s, then acts. Mouse moves do not count. | Working as a Hermes patch; verified live |
| Semantic-first routing (UIA → CDP → synthetic input) | Prefer pointer-free paths | Planned |
| Hidden desktop + live preview | Fully separate input for long tasks, no RDP | Planned |

## Install (flash_guard)

```powershell
pyw -3 path\to\kibar\flash_guard.py %LOCALAPPDATA%\kibar\flash_guard.log
```

Add the same command to `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` to start it at login. It only acts while a `cua-driver.exe` process is running.

## Notes

- Not a security sandbox. Everything runs as your user.
- Tested on Windows 10/11 Home, cua-driver 0.52.0.

## License

MIT
