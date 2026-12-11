"""Probe: can a backgrounded Chromium/Electron window be scrolled through native UIA?

Finds the first element whose Name contains NEEDLE under HWND (native IUIAutomation,
which sees Chromium's web tree), prints its bounds, calls ScrollItemPattern.ScrollIntoView,
and prints bounds again. No focus change, no synthetic input.

usage: python uia_scroll_into_view.py <hwnd> <needle>
"""
import sys
import comtypes.client

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

hwnd, needle = int(sys.argv[1]), sys.argv[2]
uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
root = uia.ElementFromHandle(hwnd)
cond = uia.CreateTrueCondition()
items = root.FindAll(U.TreeScope_Descendants, cond)
print("elements:", items.Length)
target = None
for i in range(items.Length):
    e = items.GetElement(i)
    try:
        if needle in (e.CurrentName or ""):
            target = e
            break
    except Exception:
        pass
if target is None:
    sys.exit("not found")
r = target.CurrentBoundingRectangle
print("before:", target.CurrentName, (r.left, r.top, r.right, r.bottom), "offscreen=", target.CurrentIsOffscreen)
pat = target.GetCurrentPattern(U.UIA_ScrollItemPatternId)
if not pat:
    sys.exit("no ScrollItemPattern")
pat.QueryInterface(U.IUIAutomationScrollItemPattern).ScrollIntoView()
import time; time.sleep(0.6)
r = target.CurrentBoundingRectangle
print("after: ", (r.left, r.top, r.right, r.bottom), "offscreen=", target.CurrentIsOffscreen)
