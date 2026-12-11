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
import threading
import time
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
    """Per-thread IUIAutomation (COM objects are apartment-bound). None when unavailable."""
    if getattr(_local, "failed", False):
        return None
    uia = getattr(_local, "uia", None)
    if uia is not None:
        return uia
    try:
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        _local.U = U
        _local.uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        return _local.uia
    except Exception:
        logger.debug("UIA client unavailable", exc_info=True)
        _local.failed = True
        return None


def available() -> bool:
    return _client() is not None


def _rect(el) -> tuple[int, int, int, int]:
    r = el.CurrentBoundingRectangle
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def _all(root, cond):
    found = root.FindAll(_TREE_DESCENDANTS, cond)
    return [found.GetElement(i) for i in range(found.Length)]


def scroll_into_view(hwnd: int, label: str, bounds: tuple[int, int, int, int]) -> Optional[tuple[int, int, int, int]]:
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
        for el in _all(root, uia.CreatePropertyCondition(_SCROLL_AVAILABLE_PROPERTY, True)):
            pat = el.GetCurrentPattern(_SCROLL_PATTERN)
            if not pat:
                continue
            sp = pat.QueryInterface(U.IUIAutomationScrollPattern)
            if not (sp.CurrentVerticallyScrollable if vertical else sp.CurrentHorizontallyScrollable):
                continue
            x, y, w, h = _rect(el)
            if point is not None and not (x <= point[0] < x + w and y <= point[1] < y + h):
                continue
            conts.append((w * h, sp))
        if not conts:
            return None
        # innermost container under the point first, else the biggest scrollable area (the page itself) first;
        # move on to the next candidate when one is already at its end and does not move.
        conts.sort(key=lambda c: c[0], reverse=point is None)
        step = _SMALL_INC if direction in ("down", "right") else _SMALL_DEC
        result = None
        for _, sp in conts[:4]:
            read = (lambda: sp.CurrentVerticalScrollPercent) if vertical else (lambda: sp.CurrentHorizontalScrollPercent)
            before = read()
            for _ in range(max(1, min(50, int(amount)))):
                if vertical:
                    sp.Scroll(_NO_AMOUNT, step)
                else:
                    sp.Scroll(step, _NO_AMOUNT)
            time.sleep(0.25)
            result = {"before": round(before, 1), "after": round(read(), 1)}
            if result["after"] != result["before"]:
                break
        return result
    except Exception:
        logger.debug("UIA scroll failed", exc_info=True)
        return None
