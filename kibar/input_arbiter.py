"""Input arbiter: let the agent's desktop input slip into the user's input gaps (Windows).

The agent and the human share one pointer/keyboard pipeline on a Windows desktop. When the
human holds a mouse button (text selection, drag) or is mid-keystroke, agent input either
fails silently (synthetic pen / PostMessage dropped while the human owns mouse capture) or
collides with theirs, and refused focus changes leave the taskbar stuck in "needs attention".

The arbiter does NOT wait for the human to leave the PC. Before each input action it waits
for a short quiet gap -- no physical button/key held for ``quiet_ms`` -- which
people produce constantly between keystrokes and clicks. ``max_wait_s`` bounds the wait;
after it the action runs anyway and the result says so.

Config (``computer_use.input_arbiter`` in config.yaml): ``false`` disables it; a mapping may
set ``enabled``, ``quiet_ms`` and ``max_wait_s``. Default: enabled on Windows only.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import sys
import threading
import time
from typing import Any, Callable, Optional

DEFAULT_QUIET_MS = 120
DEFAULT_MAX_WAIT_S = 8.0
_POLL_S = 0.015

# True while a mouse button or key is physically held. Mouse MOVES are deliberately ignored: the
# user reading with a moving cursor must not stall the agent; only held buttons/keys collide.
Probe = Callable[[], bool]


def _windows_probe(*, ignore_media_keys: bool = False) -> Optional[Probe]:
    if sys.platform != "win32":
        return None
    import ctypes

    user32 = ctypes.windll.user32
    user32.GetAsyncKeyState.restype = ctypes.c_short
    # Optional volume/playback exclusion; keep browser, launch and typing keys.
    keys = [vk for vk in range(0x01, 0xFF) if vk not in (0x07, 0x0A, 0x0B, 0x5E)
            and not (ignore_media_keys and 0xAD <= vk <= 0xB3)]

    def probe() -> bool:
        return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in keys)

    return probe


def settings(cfg: Optional[dict] = None) -> dict[str, Any]:
    """Resolved arbiter settings from the ``computer_use`` config block."""
    if cfg is None:
        cfg = {}
        with contextlib.suppress(Exception):
            from tools.computer_use.cua_backend import _computer_use_cfg
            cfg = _computer_use_cfg()
    raw = cfg.get("input_arbiter", True) if isinstance(cfg, dict) else True
    out = {"enabled": sys.platform == "win32", "quiet_ms": DEFAULT_QUIET_MS, "max_wait_s": DEFAULT_MAX_WAIT_S}
    if isinstance(raw, bool):
        out["enabled"] = out["enabled"] and raw
    elif isinstance(raw, dict):
        out["ignore_media_keys"] = raw.get("ignore_media_keys") is True
        if "enabled" in raw:
            out["enabled"] = bool(raw["enabled"])
        with contextlib.suppress(TypeError, ValueError):
            out["quiet_ms"] = max(0, int(raw.get("quiet_ms", out["quiet_ms"])))
        with contextlib.suppress(TypeError, ValueError, OverflowError):
            limit = float(raw.get("max_wait_s", out["max_wait_s"]))
            if math.isfinite(limit):
                out["max_wait_s"] = max(0.0, limit)
        if isinstance(raw.get("log"), str) and raw["log"].strip():
            out["log"] = os.path.expandvars(os.path.expanduser(raw["log"].strip()))
    return out


_CACHE: dict[str, Any] = {"at": -1e9, "value": None}


def cached_settings(ttl_s: float = 10.0, clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """``settings()`` re-read at most every ``ttl_s`` seconds (config edits apply without restart)."""
    now = clock()
    if _CACHE["value"] is None or now - _CACHE["at"] > ttl_s:
        _CACHE["value"], _CACHE["at"] = settings(), now
    return _CACHE["value"]


def arbitrate(action: str = "") -> Optional[dict[str, Any]]:
    """Run the configured wait before an input action; None when the arbiter is off.

    With ``input_arbiter.log`` set, each decision is appended as one JSON line
    (``t`` = wall-clock time the action was released, plus action and wait) so a test can line
    agent input up against the user's own input timeline."""
    cfg = cached_settings()
    if not cfg["enabled"]:
        return None
    gap = wait_for_user_gap(quiet_ms=cfg["quiet_ms"], max_wait_s=cfg["max_wait_s"],
                            ignore_media_keys=cfg.get("ignore_media_keys") is True)
    if cfg.get("log"):
        with contextlib.suppress(OSError):
            with open(cfg["log"], "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": round(time.time(), 3), "action": action, **gap}) + "\n")
    return gap


def guarded_click(*, revalidate: Callable[[], bool], fence: Callable[[], Optional[bool]],
                  click: Callable[[], Any]) -> bool:
    """Dispatch one background click only after an observed gap and fresh checks.

    Bind all callbacks to the same target. The lease fence must raise or return
    False on refusal. Exceptions propagate. True means dispatched, not delivered.
    """
    gap = arbitrate("click")
    if gap is None or gap.get("timed_out") is not False or gap.get("probe_error"):
        return False
    if not revalidate() or fence() is False:
        return False
    click()
    return True


WM_KIBAR_DRIVE = 0x8000 + 0x4B  # WM_APP + 0x4B, handled by %LOCALAPPDATA%/hermes/scripts/flash_guard.py


def notify_focus_guard(hwnd: Optional[int]) -> bool:
    """Tell the flash_guard which window the agent is about to drive (Windows only).

    The guard drops that window's taskbar button while the agent works on it, so a denied
    self-activation (the app trying to come to the front after a background click) cannot pop the
    auto-hide taskbar. Synchronous with a short timeout: the button must be gone *before* the input
    lands. No-op (False) when the guard is not running; never raises."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        guard = user32.FindWindowW("FlashGuard", None)
        if not guard:
            return False
        result = ctypes.c_size_t()
        ok = user32.SendMessageTimeoutW(guard, WM_KIBAR_DRIVE, ctypes.c_size_t(int(hwnd)), 0,
                                        0x0002, 1500, ctypes.byref(result))  # SMTO_ABORTIFHUNG; 1.5 s: parallel agents queue behind each other's first hide
        return bool(ok)
    except Exception:
        return False


CLAIM_TTL_S = 45.0  # an agent step (think + act) takes 10-20 s; this long without input = the agent is done here

# Inputs that may change what the window shows (navigate, switch tab, open a menu, move the page). Writing a value
# into a field (type / set_value) leaves the page as it is, so agents filling one form in parallel do not disturb
# each other.
VIEW_CHANGING = frozenset({"click", "double_click", "right_click", "middle_click", "drag", "scroll", "key"})
_state_lock = threading.Lock()


def _claims_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "hermes", "cache", "computer_use_claims")


def _load(path: str) -> dict[str, Any]:
    with contextlib.suppress(OSError, ValueError, TypeError):
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        if isinstance(rec, dict):
            return rec
    return {}


@contextlib.contextmanager
def _window_record(hwnd: int, write: bool):
    """Shared per-window record ``{"epoch", "bump_by", "bump_t", "inputs": {session: t}}``, one file per window so
    separate Hermes processes (gateway, CLI) see each other. Writes are serialised by a thread lock plus a lock
    file (best effort: after 1 s the update goes ahead unlocked rather than stall input)."""
    folder = _claims_dir()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{int(hwnd)}.json")
    lock_path, fd = path + ".lock", None
    with _state_lock:
        deadline = time.monotonic() + 1.0
        while write and fd is None and time.monotonic() < deadline:
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                with contextlib.suppress(OSError):
                    if time.time() - os.path.getmtime(lock_path) > 5:  # left behind by a crashed holder
                        os.remove(lock_path)
                time.sleep(0.01)
        try:
            rec = _load(path)
            yield rec
            if write:
                tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(rec, f)
                os.replace(tmp, path)
        finally:
            if fd is not None:
                os.close(fd)
                with contextlib.suppress(OSError):
                    os.remove(lock_path)


def _others_active(rec: dict[str, Any], owner: str, now: float, ttl_s: float) -> dict[str, float]:
    inputs = rec.get("inputs") if isinstance(rec.get("inputs"), dict) else {}
    return {o: round(now - float(t), 1) for o, t in inputs.items()
            if o != owner and isinstance(t, (int, float)) and 0 <= now - t < ttl_s}


def window_on_capture(hwnd: Optional[int], owner: str, *, ttl_s: float = CLAIM_TTL_S,
                      clock: Callable[[], float] = time.time) -> Optional[dict[str, Any]]:
    """Called when ``owner`` captures ``hwnd``: ``{"epoch", "others": {session: idle_s}}``.

    ``epoch`` is the window view this agent now knows; ``others`` are the other agents that gave this
    window input within ``ttl_s`` (working here in parallel). None when unknown; never blocks."""
    if not hwnd or not owner:
        return None
    try:
        with _window_record(hwnd, write=False) as rec:
            return {"epoch": int(rec.get("epoch", 0)), "others": _others_active(rec, owner, clock(), ttl_s)}
    except Exception:
        return None


def window_before_input(hwnd: Optional[int], owner: str, seen_epoch: Optional[int], action: str = "", *,
                        ttl_s: float = CLAIM_TTL_S, clock: Callable[[], float] = time.time) -> Optional[dict[str, Any]]:
    """``{"by", "ago_s"}`` when another agent may have changed this window's view since ``owner`` last saw it.

    Agents may share a window as long as each acts on the view it actually saw: refused when a view-changing
    input from another agent landed after ``owner``'s last capture (``seen_epoch``) or, with no capture of this
    window yet, within ``ttl_s``. When allowed and ``action`` may change the view, the epoch is bumped in the
    same locked step, so agents that captured together and click in the same instant cannot both pass.
    None otherwise, and on any I/O error (the guard never blocks on itself)."""
    if not hwnd or not owner:
        return None
    try:
        with _window_record(hwnd, write=action in VIEW_CHANGING) as rec:
            now = clock()
            epoch, by = int(rec.get("epoch", 0)), rec.get("bump_by")
            ago = now - float(rec.get("bump_t", 0) or 0)
            if by and by != owner:
                stale = epoch > seen_epoch if seen_epoch is not None else 0 <= ago < ttl_s
                if stale:
                    return {"by": str(by), "ago_s": round(ago, 1)}
            if action in VIEW_CHANGING:
                rec.update(epoch=epoch + 1, bump_by=owner, bump_t=now)
            return None
    except Exception:
        return None


def window_after_input(hwnd: Optional[int], owner: str, action: str, seen_epoch: Optional[int], *,
                       clock: Callable[[], float] = time.time) -> Optional[int]:
    """Record ``owner``'s input time (view-changing inputs already bumped the epoch in ``window_before_input``).
    Returns the epoch ``owner`` now knows: its own change counts as seen when nobody else changed the view in
    between. ``seen_epoch`` on failure."""
    if not hwnd or not owner:
        return seen_epoch
    try:
        with _window_record(hwnd, write=True) as rec:
            now = clock()
            inputs = rec.get("inputs") if isinstance(rec.get("inputs"), dict) else {}
            inputs = {o: t for o, t in inputs.items() if isinstance(t, (int, float)) and now - t < 3600}
            inputs[owner] = now
            rec["inputs"] = inputs
            epoch = int(rec.get("epoch", 0))
            if (action in VIEW_CHANGING and rec.get("bump_by") == owner
                    and seen_epoch is not None and seen_epoch >= epoch - 1):
                return epoch
            return seen_epoch
    except Exception:
        return seen_epoch


def _events_log() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "hermes", "logs", "computer_use_windows.log")


def log_window_event(hwnd: Optional[int], text: str, owner: str = "") -> None:
    """Append ``time | window title | session | text`` to the shared-window log. Never raises."""
    with contextlib.suppress(Exception):
        title = ""
        if sys.platform == "win32" and hwnd:
            import ctypes
            buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetWindowTextW(int(hwnd), buf, 256)
            title = buf.value
        path = _events_log()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {title or hwnd} | {owner or '-'} | {text}\n")


OCCLUDED_BELOW = 0.02  # visible share under which a window counts as covered (Chromium stops painting it)


def window_visibility(hwnd: Optional[int], grid: int = 16) -> Optional[float]:
    """Share (0..1) of ``hwnd``'s on-screen area that no other window covers (Windows only).

    Samples a ``grid`` x ``grid`` lattice of points inside the window and asks the window
    manager which top-level window owns each one. Click-through overlays (the agent cursors)
    are not hit-testable, so they do not count as cover. Minimized = 0. None when unknown."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        h = wintypes.HWND(int(hwnd))
        if not user32.IsWindow(h):
            return None
        if user32.IsIconic(h) or not user32.IsWindowVisible(h):
            return 0.0
        rect = wintypes.RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
            user32.GetWindowRect(h, ctypes.byref(rect))  # 9 = DWMWA_EXTENDED_FRAME_BOUNDS (no shadow)
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return None
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.MonitorFromPoint.restype = wintypes.HANDLE
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        seen = mine = 0
        for i in range(grid):
            for j in range(grid):
                pt = wintypes.POINT(rect.left + int((i + 0.5) * width / grid), rect.top + int((j + 0.5) * height / grid))
                if not user32.MonitorFromPoint(pt, 0):  # off every monitor: not a covering question
                    continue
                seen += 1
                owner = user32.WindowFromPoint(pt)
                if owner and user32.GetAncestor(owner, 2) == h.value:  # 2 = GA_ROOT
                    mine += 1
        return None if not seen else mine / seen
    except Exception:
        return None


def wait_for_user_gap(*, quiet_ms: int = DEFAULT_QUIET_MS, max_wait_s: float = DEFAULT_MAX_WAIT_S,
                      probe: Optional[Probe] = None, clock: Callable[[], float] = time.monotonic,
                      sleep: Callable[[float], None] = time.sleep,
                      ignore_media_keys: bool = False) -> dict[str, Any]:
    """Block until no button/key has been held for ``quiet_ms`` (or ``max_wait_s`` passes).

    Returns ``{"waited_ms": int, "timed_out": bool}``; returns at once when no probe is available
    (non-Windows). A probe failure never blocks input."""
    if not math.isfinite(max_wait_s):
        raise ValueError("max_wait_s must be finite")
    if probe is None:
        probe = _windows_probe(ignore_media_keys=True) if ignore_media_keys else _windows_probe()
    if probe is None:
        return {"waited_ms": 0, "timed_out": False, "probe_error": True}
    start = clock()
    deadline = start + max_wait_s
    quiet_since = start
    while True:
        try:
            busy = probe()
        except Exception:
            return {"waited_ms": int((clock() - start) * 1000), "timed_out": False, "probe_error": True}
        now = clock()
        if busy:
            quiet_since = None
        elif quiet_since is None:
            quiet_since = now
        if (quiet_since is not None and (now - quiet_since) * 1000 >= quiet_ms
                and (now <= deadline or (max_wait_s == 0 and quiet_ms == 0))):
            return {"waited_ms": int((now - start) * 1000), "timed_out": False}
        if now >= deadline:
            return {"waited_ms": int((now - start) * 1000), "timed_out": True}
        sleep(_POLL_S)
