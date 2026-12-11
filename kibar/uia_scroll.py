"""Background scrolling through native UI Automation (Windows).

Chromium/Electron windows drop posted wheel and key events while they are in the background, so cua-driver
answers ``background_unavailable`` for scroll there, and an element-index click on an item outside the scrolled
viewport lands on whatever covers that screen point. Both apps still expose UIA ``ScrollPattern`` (containers)
and ``ScrollItemPattern`` (every element) through their accessibility tree, and those calls move the page
without focus, cursor or z-order changes. App-agnostic: any UIA provider that implements the patterns works.

Needs ``comtypes`` (pure Python). Without it every function returns None and callers keep their old behaviour.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

logger = logging.getLogger(__name__)

_local = threading.local()
_NAME_PROPERTY = 30005
_SCROLL_AVAILABLE_PROPERTY = 30034
_SCROLL_PATTERN = 10004
_SCROLL_ITEM_PATTERN = 10017
_TREE_DESCENDANTS = 4
# ScrollAmount enum
_LARGE_DEC, _SMALL_DEC, _NO_AMOUNT, _LARGE_INC, _SMALL_INC = 0, 1, 2, 3, 4


def _client():
    """IUIAutomation for the dedicated UIA thread. None when unavailable. Only call on ``_run``'s thread."""
    if time.time() - getattr(_local, "failed_at", 0.0) < 60.0:  # retry later (e.g. comtypes installed meanwhile)
        return None
    uia = getattr(_local, "uia", None)
    if uia is not None:
        return uia
    try:
        # comtypes initialises COM on the importing thread at import time; host threads (gateway workers) may
        # already be in another apartment (RPC_E_CHANGED_MODE). Everything UIA runs on our own fresh thread, MTA.
        sys.coinit_flags = 0
        # If comtypes was already imported elsewhere, its import-time init ran on THAT thread, not this one:
        # initialise COM here explicitly (MTA). S_FALSE / RPC_E_CHANGED_MODE are harmless on a fresh thread.
        import ctypes
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        import comtypes
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        _local.U = U
        _local.uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        return _local.uia
    except Exception:
        logger.warning("computer_use: UIA background scroll unavailable", exc_info=True)
        _local.failed_at = time.time()
        return None


_executor: Optional[ThreadPoolExecutor] = None
_executor_lock = threading.Lock()


def _run(fn, *args, timeout: float = 15.0):
    """Run ``fn`` on the single dedicated UIA thread; None on timeout or error."""
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kibar-uia")
    try:
        return _executor.submit(fn, *args).result(timeout=timeout)
    except Exception:
        logger.debug("UIA call failed", exc_info=True)
        return None


def available() -> bool:
    return bool(_run(lambda: _client() is not None))


def _rect(el) -> tuple[int, int, int, int]:
    r = el.CurrentBoundingRectangle
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def _all(root, cond):
    found = root.FindAll(_TREE_DESCENDANTS, cond)
    return [found.GetElement(i) for i in range(found.Length)]


def scroll_into_view(hwnd: int, label: str, bounds: tuple[int, int, int, int]) -> Optional[tuple[int, int, int, int]]:
    return _run(_scroll_into_view, hwnd, label, bounds)


def _scroll_into_view(hwnd, label, bounds):
    """Scroll the element named ``label`` nearest to ``bounds`` (x, y, w, h) into view; return its new bounds."""
    uia = _client()
    if uia is None or not hwnd or not label:
        return None
    try:
        U = _local.U
        root = uia.ElementFromHandle(hwnd)
        cands = _all(root, uia.CreatePropertyCondition(_NAME_PROPERTY, label))
        if not cands:
            return None
        cx, cy = bounds[0] + bounds[2] / 2, bounds[1] + bounds[3] / 2

        def dist(el):
            x, y, w, h = _rect(el)
            return abs(x + w / 2 - cx) + abs(y + h / 2 - cy)

        target = min(cands, key=dist)
        pat = target.GetCurrentPattern(_SCROLL_ITEM_PATTERN)
        if not pat:
            return None
        pat.QueryInterface(U.IUIAutomationScrollItemPattern).ScrollIntoView()
        time.sleep(0.35)  # let the renderer apply the scroll before bounds are read back / clicked
        return _rect(target)
    except Exception:
        logger.debug("ScrollIntoView failed", exc_info=True)
        return None


def scroll(hwnd: int, direction: str, amount: int = 3, point: Optional[tuple[int, int]] = None) -> Optional[dict]:
    """Scroll ``amount`` wheel-ticks' worth (~100 px each) up/down in the window, in the column of ``point``.

    Uses ScrollItemPattern.ScrollIntoView on an element that is off-screen in that direction. NOT ScrollPattern:
    Chromium/Electron activates its window (steals the foreground) when ScrollPattern.Scroll/SetScrollPercent is
    called, while ScrollIntoView leaves focus alone (measured). Returns {"shift_px": n, "located": True} or None.
    """
    return _run(_scroll, hwnd, direction, amount, point)


_OFFSCREEN_PROPERTY = 30022
_TICK_PX = 100


def _window_rect(hwnd):
    import ctypes
    import ctypes.wintypes as wt
    rc = wt.RECT()
    if not ctypes.windll.user32.GetWindowRect(int(hwnd), ctypes.byref(rc)):
        return None
    return rc.left, rc.top, rc.right, rc.bottom


def _scroll(hwnd, direction, amount, point):
    uia = _client()
    if uia is None or not hwnd or direction not in ("up", "down"):
        return None
    wr = _window_rect(hwnd)
    if wr is None:
        return None
    left, top, right, bottom = wr
    cx = point[0] if point is not None else (left + right) // 2
    ref_y = point[1] if point is not None else (top + bottom) // 2
    try:
        U = _local.U
        root = uia.ElementFromHandle(hwnd)
        cands = []
        for el in _all(root, uia.CreatePropertyCondition(_OFFSCREEN_PROPERTY, True)):
            x, y, w, h = _rect(el)
            if w <= 1 or h <= 1 or h > (bottom - top) // 2 or not (x <= cx < x + w):
                continue
            if (direction == "down" and y > ref_y) or (direction == "up" and y + h < ref_y):
                cands.append((el, y, h))
        if not cands:  # content not in the accessibility tree (lazy lists): guarded ScrollPattern fallback
            return _pattern_scroll(uia, U, root, hwnd, direction, amount, point)
        n = max(1, min(50, int(amount)))
        if direction == "down":
            edge = min(y for _, y, _ in cands)
            goal = edge + (n - 1) * _TICK_PX
            el, y0, _ = min(cands, key=lambda c: abs(c[1] - goal))
        else:
            edge = max(y + h for _, y, h in cands)
            goal = edge - (n - 1) * _TICK_PX
            el, y0, _ = min(cands, key=lambda c: abs(c[1] + c[2] - goal))
        pat = el.GetCurrentPattern(_SCROLL_ITEM_PATTERN)
        if not pat:
            return None
        pat.QueryInterface(U.IUIAutomationScrollItemPattern).ScrollIntoView()
        time.sleep(0.3)
        return {"shift_px": abs(y0 - _rect(el)[1]), "located": True}
    except Exception:
        logger.debug("UIA scroll failed", exc_info=True)
        return None


def _containers_at(uia, U, hwnd, point, vertical):
    """Scrollable ancestors of the element at ``point`` (screen coords), innermost first, only when that element
    belongs to ``hwnd``. Chromium often reports degenerate (1x1) bounds for scroll containers, so a bounds test
    misses them; the ancestor chain does not."""
    pt = U.tagPOINT(int(point[0]), int(point[1]))
    try:
        el = uia.ElementFromPoint(pt)
    except Exception:
        return []
    try:
        import ctypes
        import ctypes.wintypes as wt
        user32 = ctypes.windll.user32
        if user32.GetAncestor(user32.WindowFromPoint(wt.POINT(int(point[0]), int(point[1]))), 2) != hwnd:
            return []
    except Exception:
        return []
    walker, found = uia.ControlViewWalker, []
    for _ in range(60):
        if el is None:
            break
        try:
            pat = el.GetCurrentPattern(_SCROLL_PATTERN)
            if pat:
                sp = pat.QueryInterface(U.IUIAutomationScrollPattern)
                if sp.CurrentVerticallyScrollable if vertical else sp.CurrentHorizontallyScrollable:
                    found.append((None, sp))
            el = walker.GetParentElement(el)
        except Exception:
            break
    return found


_IDLE_BEFORE_PATTERN_S = 1.0
_IDLE_WAIT_MAX_S = 6.0


def _user_idle_s() -> float:
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0


def _watch_foreground(prev: int, target: int, done: "threading.Event", tail_s: float = 0.4) -> bool:
    """Chromium activates its window when ScrollPattern is used; hand the foreground straight back."""
    import ctypes
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    restored, end = False, None
    while True:
        if done.is_set() and end is None:
            end = time.time() + tail_s
        if end is not None and time.time() > end:
            return restored
        fg = u32.GetForegroundWindow()
        if fg and prev and prev != target and u32.GetAncestor(fg, 2) == target:
            a = u32.GetWindowThreadProcessId(fg, None)
            b = k32.GetCurrentThreadId()
            u32.AttachThreadInput(b, a, True)
            u32.SetForegroundWindow(prev)
            u32.AttachThreadInput(b, a, False)
            restored = True
        time.sleep(0.002)


def _pattern_scroll(uia, U, root, hwnd, direction, amount, point):
    """Fallback when the off-screen content is not exposed: UIA ScrollPattern, which makes Chromium take the
    foreground. Only while the user has been idle for a moment, and the foreground is handed back at once."""
    import ctypes
    u32 = ctypes.windll.user32
    deadline = time.time() + _IDLE_WAIT_MAX_S
    while _user_idle_s() < _IDLE_BEFORE_PATTERN_S:
        if time.time() > deadline:
            return None  # user keeps working: do not risk their keystrokes landing in the target
        time.sleep(0.1)
    vertical = True
    conts = _containers_at(uia, U, hwnd, point, vertical) if point is not None else []
    if not conts:
        for el in _all(root, uia.CreatePropertyCondition(_SCROLL_AVAILABLE_PROPERTY, True)):
            pat = el.GetCurrentPattern(_SCROLL_PATTERN)
            if not pat:
                continue
            sp = pat.QueryInterface(U.IUIAutomationScrollPattern)
            if not sp.CurrentVerticallyScrollable:
                continue
            x, y, w, h = _rect(el)
            degenerate = w <= 1 or h <= 1
            if point is not None and not degenerate and not (x <= point[0] < x + w and y <= point[1] < y + h):
                continue
            conts.append((float("inf") if degenerate else w * h, sp))
        conts.sort(key=lambda c: c[0], reverse=point is None)
    prev = u32.GetForegroundWindow()
    win = _window_rect(hwnd)
    win_h = max(1, (win[3] - win[1]) if win else 1000)
    for size, sp in conts[:4]:
        before = sp.CurrentVerticalScrollPercent
        view = sp.CurrentVerticalViewSize or 100.0
        delta = max(1, min(50, int(amount))) * _TICK_PX * view / win_h
        target = max(0.0, min(100.0, before + (delta if direction == "down" else -delta)))
        if target == before:
            continue
        done, result = threading.Event(), {}
        watcher = threading.Thread(target=lambda: result.update(r=_watch_foreground(prev, hwnd, done)), daemon=True)
        watcher.start()  # watching BEFORE the call: hand the foreground back the moment Chromium takes it
        try:
            sp.SetScrollPercent(-1.0, target)  # one call: the activation happens once
        finally:
            done.set()
            watcher.join(1.5)
        after = sp.CurrentVerticalScrollPercent
        if after != before:
            return {"shift_px": None, "percent": (round(before, 1), round(after, 1)),
                    "located": size is None or size != float("inf"), "focus_restored": bool(result.get("r"))}
    return {"shift_px": 0, "located": True}
