"""Live check of the UIA background-scroll path through Hermes' real computer_use dispatch.

Runs outside the gateway against the working tree: capture Claude, scroll the page in the background,
click an off-screen sidebar item by element index. Prints each JSON result head and the foreground window.
usage: python live_uia_scroll_check.py <hermes_repo> <pid> <hwnd> <offscreen_label>
"""
import ctypes
import json
import sys

repo, pid, hwnd, label = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
sys.path.insert(0, repo)
from tools.computer_use import tool  # noqa: E402


def fg():
    h = ctypes.windll.user32.GetForegroundWindow()
    b = ctypes.create_unicode_buffer(200)
    ctypes.windll.user32.GetWindowTextW(h, b, 200)
    return b.value


backend = tool._new_backend("unrestricted")
backend.start()
sid = "kibar-live-check"
d = lambda a, args: tool._dispatch(backend, a, args, session_id=sid, arbitrate=True)  # noqa: E731


def cap():
    r = d("capture", {"mode": "ax", "pid": pid, "window_id": hwnd})
    return json.loads(r) if isinstance(r, str) else r


print("foreground before:", fg())
c = cap()
print("elements:", c.get("total_elements"))
out = json.loads(d("scroll", {"direction": "up", "amount": 10, "coordinate": [1100, 700]}))
print("scroll sidebar up:", out.get("ok"), out.get("message", out.get("error"))[:160])
c = cap()
el = next(e for e in c["elements"] if e["label"] == label) if any(e["label"] == label for e in c["elements"]) else None
if el is None:
    import pathlib
    full = json.loads(pathlib.Path(c["elements_file"]).read_text(encoding="utf-8"))
    items = full.get("elements", full) if isinstance(full, dict) else full
    el = next(e for e in items if e.get("label") == label)
print("target:", el["index"], el["label"], el["bounds"])
out = json.loads(d("click", {"element": el["index"]}))
print("click:", out.get("ok"), (out.get("message") or out.get("error"))[:260])
print("foreground after:", fg())
backend.stop()
