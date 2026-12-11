"""flash_guard: stop taskbar flashing caused by agent (computer_use) focus-steal attempts.

Windows refuses a background SetForegroundWindow (foreground lock) and flashes the target's
taskbar button instead. Chromium/Electron apps (Claude, Edge, Obsidian) also try to activate
themselves when cua-driver reads or drives them. This watcher listens for HSHELL_FLASH and,
while a cua-driver process is running, immediately stops the flash (FlashWindowEx FLASHW_STOP).
Focus is never changed. Other apps' flashes pass through when no cua-driver is running.

Usage: pythonw flash_guard.py [log_path]
"""
import ctypes, ctypes.wintypes as wt, os, sys, time

u32 = ctypes.windll.user32; k32 = ctypes.windll.kernel32
LOG = sys.argv[1] if len(sys.argv) > 1 else None
HSHELL_FLASH = 0x8006
AGENT_EXES = {"cua-driver.exe"}

class FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("hwnd", wt.HWND), ("dwFlags", wt.DWORD), ("uCount", wt.UINT), ("dwTimeout", wt.DWORD)]

class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD), ("szExeFile", wt.WCHAR * 260)]

k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.GetModuleHandleW.restype = wt.HMODULE
u32.GetForegroundWindow.restype = wt.HWND
u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
u32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID]
u32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]

def agent_running() -> bool:
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    e = PROCESSENTRY32W(); e.dwSize = ctypes.sizeof(e)
    found = False
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        if e.szExeFile.lower() in AGENT_EXES:
            found = True; break
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return found

def title(hwnd):
    b = ctypes.create_unicode_buffer(200); u32.GetWindowTextW(hwnd, b, 200); return b.value

def log(line):
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")

def stop_flash(hwnd):
    fi = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0, 0, 0)  # FLASHW_STOP
    u32.FlashWindowEx(ctypes.byref(fi))

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]; u32.DefWindowProcW.restype = ctypes.c_ssize_t
SHELLMSG = u32.RegisterWindowMessageW("SHELLHOOK")

# --- Pre-emptive hide -------------------------------------------------------------------------
# A flash on a window that has no taskbar button cannot pop the auto-hide taskbar (measured: 0 px
# movement vs. a ~1.1 s pop when the button exists, and clearing after the fact cannot beat the
# shell's own animation). So computer_use tells us which window it is about to drive
# (PostMessage WM_KIBAR_DRIVE, wParam = hwnd); we drop its button (pinned icons stay, only the
# "running" underline goes) and put it back once the agent has left it alone for IDLE_S seconds or
# the user switches to it.
WM_KIBAR_DRIVE = 0x8000 + 0x4B   # WM_APP + 0x4B
SWEEP_TIMER = 1
IDLE_S = 30.0  # LLM turns between agent actions often take 10-20 s
# A window whose flash we swallowed while hidden still "wants attention": Chromium repeats the request
# after the button comes back, which pops the auto-hide taskbar. Keep such buttons hidden until the user
# switches to the window (that clears the request) or this long.
PENDING_IDLE_S = 300.0
# Flashes from a window we restored this recently are still the agent's doing (late Chromium repeats),
# even if the agent process is momentarily gone (gateway restart).
RECENT_S = 120.0
RECENT: dict[int, float] = {}
HIDDEN: dict[int, dict] = {}     # hwnd -> {"last": ts, "fg_ticks": n}
STATE = os.path.join(os.path.dirname(LOG) if LOG else os.path.dirname(os.path.abspath(__file__)), "flash_guard_hidden.txt")

def _save_hidden():
    try:
        with open(STATE, "w", encoding="utf-8") as f:
            f.write("\n".join(str(h) for h in HIDDEN))
    except OSError:
        pass

def drive(target: int):
    if not target or not u32.IsWindow(wt.HWND(target)):
        return
    if target == (u32.GetForegroundWindow() or 0):
        return  # the user is in it: a flash cannot happen and the underline must stay
    entry = HIDDEN.get(target)
    if entry is None:
        try:
            _taskbar()(5, wt.HWND(target))  # DeleteTab
        except Exception as e:
            log(f"hide failed: '{title(wt.HWND(target))}' {e!r}"); return
        HIDDEN[target] = {"last": time.time(), "fg_ticks": 0}
        _save_hidden()
        time.sleep(0.15)  # let the shell drop the button before the caller's input lands
        log(f"hid button: '{title(wt.HWND(target))}'")
    else:
        entry["last"] = time.time()

def restore(target: int, why: str):
    HIDDEN.pop(target, None)
    _save_hidden()
    if not u32.IsWindow(wt.HWND(target)):
        return
    stop_flash(wt.HWND(target))
    try:
        _taskbar()(4, wt.HWND(target))  # AddTab
        if why == "agent idle":
            RECENT[target] = time.time()
        else:
            RECENT.pop(target, None)
        log(f"restored button ({why}): '{title(wt.HWND(target))}'")
    except Exception as e:
        log(f"restore failed: '{title(wt.HWND(target))}' {e!r}")

def sweep():
    now = time.time(); fg = u32.GetForegroundWindow() or 0
    for h, e in list(HIDDEN.items()):
        if not u32.IsWindow(wt.HWND(h)):
            HIDDEN.pop(h, None); _save_hidden(); continue
        # Two consecutive foreground ticks = the user really switched to it (a foreground-mode
        # agent action fronts it only for a moment and then restores the user's window).
        e["fg_ticks"] = e["fg_ticks"] + 1 if h == fg else 0
        if e["fg_ticks"] >= 2:
            restore(h, "user switched to it")
        elif now - e["last"] > (PENDING_IDLE_S if e.get("pending") else IDLE_S):
            restore(h, "agent idle")

def restore_leftovers():
    """Re-add buttons a previous guard hid but could not restore (killed, crashed, logoff)."""
    try:
        with open(STATE, encoding="utf-8") as f:
            ids = [int(x) for x in f.read().split() if x.strip().isdigit()]
    except OSError:
        return
    for h in ids:
        restore(h, "left over from previous run")

def wndproc(hwnd, msg, wp, lp):
    if msg == WM_KIBAR_DRIVE:
        drive(int(wp or 0))
        return 0
    if msg == SHELLMSG and wp == HSHELL_FLASH and (lp or 0) in HIDDEN:
        stop_flash(wt.HWND(lp))  # button is gone: just stop it, never re-add here
        HIDDEN[lp]["last"] = time.time()
        HIDDEN[lp]["pending"] = True
        log(f"silent flash (button hidden): '{title(wt.HWND(lp))}'")
        return 0
    if msg == SHELLMSG and wp == HSHELL_FLASH:
        target = wt.HWND(lp)
        recent = time.time() - RECENT.get(lp, 0) < RECENT_S
        if (recent or agent_running()) and lp != u32.GetForegroundWindow():
            stop_flash(target)
            # Stopping the flash leaves the taskbar's "needs attention" state behind (auto-hide
            # taskbar then stays up until the user clicks the app). Re-create the button shortly
            # after, once the shell has finished its flash bookkeeping.
            u32.SetTimer(hwnd, lp & 0x7FFFFFFF or 1, 300, None)
            log(f"stopped flash: '{title(target)}'")
        else:
            log(f"passed flash: '{title(target)}'")
    elif msg == 0x0113 and wp == SWEEP_TIMER:
        sweep()
        return 0
    elif msg == 0x0113:  # WM_TIMER: wp = target hwnd id
        u32.KillTimer(hwnd, wp)
        if wp not in HIDDEN:
            clear_attention(wt.HWND(wp))
        return 0
    return u32.DefWindowProcW(hwnd, msg, wp, lp)

def clear_attention(target):
    """Remove + re-add the taskbar tab (ITaskbarList DeleteTab/AddTab). This drops the
    "needs attention" state without hiding the window or moving focus (tested on Claude, where
    hide/show did not clear it)."""
    if not u32.IsWindow(target) or target.value == u32.GetForegroundWindow():
        return
    stop_flash(target)
    try:
        tb = _taskbar()
        tb(5, target); time.sleep(0.05); tb(4, target)   # DeleteTab, AddTab
        log(f"cleared attention: '{title(target)}'")
    except Exception as e:  # never let the guard die
        log(f"clear failed: '{title(target)}' {e!r}")

_TB = None
def _taskbar():
    global _TB
    if _TB is None:
        ole = ctypes.windll.ole32
        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]
        def guid(s):
            g = GUID(); ole.CLSIDFromString(ctypes.c_wchar_p(s), ctypes.byref(g)); return g
        clsid = guid("{56FDF344-FD6D-11d0-958A-006097C9A090}"); iid = guid("{56FDF342-FD6D-11d0-958A-006097C9A090}")
        ptr = ctypes.c_void_p()
        hr = ole.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr))
        if hr != 0:
            raise OSError(f"CoCreateInstance TaskbarList hr={hr & 0xffffffff:#x}")
        vt = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        def call(index, hwnd=None):
            if hwnd is None:
                return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vt[index])(ptr)
            return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.HWND)(vt[index])(ptr, hwnd)
        call(3)  # HrInit
        _TB = (ptr, call)
    return _TB[1]

class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]

def main():
    if u32.FindWindowW("FlashGuard", None):
        return  # already running
    ctypes.windll.ole32.CoInitialize(None)
    proc = WNDPROC(wndproc)
    wc = WNDCLASS(lpfnWndProc=proc, lpszClassName="FlashGuard", hInstance=k32.GetModuleHandleW(None))
    u32.RegisterClassW(ctypes.byref(wc))
    u32.CreateWindowExW.restype = wt.HWND
    hwnd = u32.CreateWindowExW(0, "FlashGuard", "FlashGuard", 0, 0, 0, 0, 0, None, None, wc.hInstance, None)
    if not u32.RegisterShellHookWindow(hwnd):
        log("RegisterShellHookWindow failed"); return
    # Let a medium-IL computer_use process post WM_KIBAR_DRIVE even if this guard is elevated.
    u32.ChangeWindowMessageFilterEx(hwnd, WM_KIBAR_DRIVE, 1, None)
    restore_leftovers()
    u32.SetTimer(hwnd, SWEEP_TIMER, 500, None)
    log("started")
    msg = wt.MSG()
    try:
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg)); u32.DispatchMessageW(ctypes.byref(msg))
    finally:
        for h in list(HIDDEN):
            restore(h, "guard exiting")

if __name__ == "__main__":
    main()
