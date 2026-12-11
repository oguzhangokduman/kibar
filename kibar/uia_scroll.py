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
    return _run(_scroll, hwnd, direction, amount, point)


def _scroll(hwnd, direction, amount, point):
    """Scroll the innermost UIA scroll container under ``point`` (screen coords), or the largest one in the window,
    ``amount`` small increments in ``direction``. Returns {"before": pct, "after": pct} or None."""
    uia = _client()
    if uia is None or not hwnd or direction not in ("up", "down", "left", "right"):
        return None
    vertical = direction in ("up", "down")
    try:
        U = _local.U
        root = uia.ElementFromHandle(hwnd)
        conts = []
        if point is not None:
            conts = _containers_at(uia, U, hwnd, point, vertical)
        for el in ([] if conts else _all(root, uia.CreatePropertyCondition(_SCROLL_AVAILABLE_PROPERTY, True))):
            pat = el.GetCurrentPattern(_SCROLL_PATTERN)
            if not pat:
                continue
            sp = pat.QueryInterface(U.IUIAutomationScrollPattern)
            if not (sp.CurrentVerticallyScrollable if vertical else sp.CurrentHorizontallyScrollable):
                continue
            x, y, w, h = _rect(el)
            # Chromium reports some scroll containers with degenerate 1x1 bounds: they cannot be located, so keep
            # them as last-resort candidates (tried after real matches; one that does not move is skipped).
            degenerate = w <= 1 or h <= 1
            if point is not None and not degenerate and not (x <= point[0] < x + w and y <= point[1] < y + h):
                continue
            conts.append((float("inf") if degenerate else w * h, sp))
        if not conts:
            return None
        # innermost container under the point first, else the biggest scrollable area (the page itself) first;
        # move on to the next candidate when one is already at its end and does not move.
        if not (conts and conts[0][0] is None):  # ancestor walk results are already innermost-first
            conts.sort(key=lambda c: c[0], reverse=point is None)
        step = _SMALL_INC if direction in ("down", "right") else _SMALL_DEC
        result = None
        for size, sp in conts[:4]:
            read = (lambda: sp.CurrentVerticalScrollPercent) if vertical else (lambda: sp.CurrentHorizontalScrollPercent)
            before = read()
            for _ in range(max(1, min(50, int(amount)))):
                if vertical:
                    sp.Scroll(_NO_AMOUNT, step)
                else:
                    sp.Scroll(step, _NO_AMOUNT)
            time.sleep(0.25)
            result = {"before": round(before, 1), "after": round(read(), 1), "located": size != float("inf")}
            if result["after"] != result["before"]:
                break
        return result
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
