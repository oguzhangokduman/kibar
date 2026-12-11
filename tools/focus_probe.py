"""Which background action makes a Chromium window take the foreground?

Puts HOME (a window title substring, e.g. Hermes) in front, runs one action against TARGET hwnd, then samples
the foreground window every 25 ms for 3 s. usage: python focus_probe.py <hermes_repo> <target_hwnd> <home_title> <action>
actions: uia_scroll | uia_into_view:<label> | none
"""
import ctypes
import ctypes.wintypes as wt
import sys
import time

repo, target, home_title, action = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
sys.path.insert(0, repo)
u32 = ctypes.windll.user32


def title(h):
    b = ctypes.create_unicode_buffer(200)
    u32.GetWindowTextW(h, b, 200)
    return b.value


def find(sub):
    found = []
    cb = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)(
        lambda h, _: (found.append(h) if u32.IsWindowVisible(h) and sub in title(h) else None) or True)
    u32.EnumWindows(cb, 0)
    return found[0] if found else None


def front(h):
    u32.keybd_event(0x12, 0, 0, 0)  # ALT down/up lets SetForegroundWindow through
    u32.keybd_event(0x12, 0, 2, 0)
    u32.SetForegroundWindow(h)


home = find(home_title)
front(home)
time.sleep(1.0)
print("before:", title(u32.GetForegroundWindow()))
if action == "uia_scroll":
    from tools.computer_use import uia_scroll
    print("result:", uia_scroll.scroll(target, "down", 5, (1500, 700)))
elif action.startswith("uia_into_view:"):
    from tools.computer_use import uia_scroll
    print("result:", uia_scroll.scroll_into_view(target, action.split(":", 1)[1], (0, 0, 1, 1)))
t0, seen = time.time(), []
while time.time() - t0 < 3:
    t = title(u32.GetAncestor(u32.GetForegroundWindow(), 2))
    if not seen or seen[-1][1] != t:
        seen.append((round(time.time() - t0, 3), t))
    time.sleep(0.025)
print("foreground timeline:", seen)
