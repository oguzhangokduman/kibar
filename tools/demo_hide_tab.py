"""Demo: hide a window's taskbar button while the agent drives it, so a denied self-activation
(flash) cannot pop the auto-hide taskbar. Shows a no-focus guide on the secondary monitor.

Usage: pyw -3 demo_hide_tab.py <log.jsonl> <hwnd> [<hwnd> ...]   (first hwnd gets the test flash)
"""
import ctypes
import ctypes.wintypes as wt
import json
import sys
import time
import tkinter as tk

ctypes.windll.shcore.SetProcessDpiAwareness(2)
ctypes.windll.ole32.CoInitialize(None)
u32 = ctypes.windll.user32
ONLY_HIDDEN = "--only-hidden" in sys.argv
_args = [a for a in sys.argv[1:] if a != "--only-hidden"]
LOG = _args[0]
HWNDS = [int(x) for x in _args[1:]]


def taskbar_hidden() -> bool:
    """Auto-hide taskbar fully retracted and not the foreground window."""
    tray = u32.FindWindowW("Shell_TrayWnd", None)
    r = wt.RECT()
    u32.GetWindowRect(tray, ctypes.byref(r))
    mon = u32.MonitorFromWindow(tray, 1)
    mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(MONITORINFO)
    u32.GetMonitorInfoW(mon, ctypes.byref(mi))
    return r.top >= mi.rcMonitor.bottom - 4 and u32.GetForegroundWindow() != tray


def log(event, **kw):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 3), "event": event, **kw}, ensure_ascii=False) + "\n")


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


def _guid(s):
    g = GUID()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(s), ctypes.byref(g))
    return g


_ptr = ctypes.c_void_p()
ctypes.windll.ole32.CoCreateInstance(ctypes.byref(_guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")), None, 1,
                                     ctypes.byref(_guid("{56FDF342-FD6D-11d0-958A-006097C9A090}")), ctypes.byref(_ptr))
_vt = ctypes.cast(ctypes.cast(_ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))


def tb(index, hwnd=None):
    if hwnd is None:
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(_vt[index])(_ptr)
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.HWND)(_vt[index])(_ptr, wt.HWND(hwnd))


tb(3)  # HrInit


class FWI(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("hwnd", wt.HWND), ("dwFlags", wt.DWORD), ("uCount", wt.UINT), ("dwTimeout", wt.DWORD)]


def flash(h):
    f = FWI(ctypes.sizeof(FWI), wt.HWND(h), 2, 3, 0)  # FLASHW_TRAY x3
    u32.FlashWindowEx(ctypes.byref(f))
    log("flash", hwnd=h)


def hide_tabs():
    for h in HWNDS:
        tb(5, h)
    log("hidden", hwnds=HWNDS)


def show_tabs():
    for h in HWNDS:
        tb(4, h)
    log("shown", hwnds=HWNDS)


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def secondary_origin():
    found = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(hm, _d, _r, _l):
        mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(MONITORINFO)
        u32.GetMonitorInfoW(hm, ctypes.byref(mi))
        found.append((mi.rcWork.left, mi.rcWork.top, bool(mi.dwFlags & 1)))
        return True

    u32.EnumDisplayMonitors(None, None, proc(cb), 0)
    for left, top, primary in found:
        if not primary:
            return left, top
    return 0, 0


# (seconds, title, body, action at step start, action mid-step)
STEPS = [
    (10, "1 · ŞU ANKİ HAL", "Fareyi ana ekranın en altına götür,\ngörev çubuğu açılsın. Claude ve\nAntigravity simgelerine bak.", None, None),
    (10, "2 · DÜĞMELER GİZLENDİ", "Görev çubuğu hâlâ açık olsun.\nClaude kayboldu mu? Antigravity\n(sabitli) nasıl görünüyor?", hide_tabs, None),
    (9, "3 · FAREYİ YUKARI AL", "Fareyi ekranın ortasına al,\ngörev çubuğu gizlensin.\n5. saniyede Claude 'bildirim' yapacak.", None, ("flash", 5)),
    (6, "4 · DÜĞMELER GERİ", "Gizleme bitti. Fareyi ortada tut.", show_tabs, None),
    (9, "5 · BUGÜNKÜ HAL (karşılaştırma)", "Fareyi ortada tut. 4. saniyede\nClaude aynı 'bildirimi' yapacak\n(düğme görünürken).", None, ("flash", 4)),
    (8, "BİTTİ", "Görev çubuğunu açıp Claude'un geri\ngeldiğini kontrol et. Sonra Hermes'e\ngördüklerini yaz.", None, None),
]
if ONLY_HIDDEN:
    STEPS = [
        (8, "HAZIRLAN", "Görev çubuğuna DOKUNMA, tıklama.\nFareyi ana ekranın ortasında tut.\nGörev çubuğunu izle.", hide_tabs, None),
        (6, "BİLDİRİM 1", "Claude 'bildirim' yapıyor\n(düğme gizli). Görev çubuğu açıldı mı?", None, ("flash", 2)),
        (6, "BİLDİRİM 2", "Bir tane daha.", None, ("flash", 2)),
        (6, "BİLDİRİM 3", "Son bir tane.", None, ("flash", 2)),
        (6, "BİTTİ", "Düğmeler geri geldi. Hermes'e\ngördüklerini yaz.", show_tabs, None),
    ]

root = tk.Tk()
root.overrideredirect(True)
root.attributes("-topmost", True)
root.attributes("-alpha", 0.93)
x0, y0 = secondary_origin()
root.geometry(f"520x210+{x0 + 16}+{y0 + 16}")
root.configure(bg="#1e1e2e")
title = tk.Label(root, font=("Segoe UI", 18, "bold"), fg="#f9e2af", bg="#1e1e2e")
body = tk.Label(root, font=("Segoe UI", 12), fg="#cdd6f4", bg="#1e1e2e", justify="left")
timer = tk.Label(root, font=("Segoe UI", 11), fg="#a6adc8", bg="#1e1e2e")
for w in (title, body, timer):
    w.pack(anchor="w", padx=16)
title.pack_configure(pady=(12, 2))
root.update_idletasks()
hwnd = u32.GetParent(root.winfo_id()) or root.winfo_id()
u32.SetWindowLongW(hwnd, -20, u32.GetWindowLongW(hwnd, -20) | 0x08000000 | 0x00000080)

state = {"i": -1, "end": 0.0, "start": 0.0, "mid_done": False}


def next_step():
    state["i"] += 1
    if state["i"] >= len(STEPS):
        finish()
        return
    secs, t, b, act, _ = STEPS[state["i"]]
    title.config(text=t)
    body.config(text=b)
    state["start"] = time.time()
    state["end"] = state["start"] + secs
    state["mid_done"] = False
    log("step", index=state["i"], title=t)
    if act:
        act()


def finish():
    show_tabs()  # safety: idempotent re-add
    log("exit")
    root.destroy()


def tick():
    secs, _, _, _, mid = STEPS[state["i"]]
    now = time.time()
    if mid and not state["mid_done"] and now - state["start"] >= mid[1]:
        if taskbar_hidden():
            state["mid_done"] = True
            hide_tabs()  # the running flash_guard re-adds tabs after each flash; re-hide first
            time.sleep(0.2)
            flash(HWNDS[0])
        else:  # never flash while the taskbar is already up: hold the step until it retracts
            state["end"] = max(state["end"], now + 1.0)
            body.config(text="Görev çubuğu açık/odakta: kapanmasını\nbekliyorum. Başka bir pencereye tıkla.")
    left = state["end"] - now
    timer.config(text=f"{left:4.1f} sn")
    if left <= 0:
        next_step()
        if state["i"] >= len(STEPS):
            return
    root.after(20, tick)


try:
    log("start", hwnds=HWNDS)
    next_step()
    root.after(20, tick)
    root.mainloop()
finally:
    for h in HWNDS:
        tb(4, h)
