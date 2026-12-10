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

def wndproc(hwnd, msg, wp, lp):
    if msg == SHELLMSG and wp == HSHELL_FLASH:
        target = wt.HWND(lp)
        if agent_running() and lp != u32.GetForegroundWindow():
            stop_flash(target)
            # Stopping the flash leaves the taskbar's "needs attention" state behind (auto-hide
            # taskbar then stays up until the user clicks the app). Re-create the button shortly
            # after, once the shell has finished its flash bookkeeping.
            u32.SetTimer(hwnd, lp & 0x7FFFFFFF or 1, 300, None)
            log(f"stopped flash: '{title(target)}'")
        else:
            log(f"passed flash: '{title(target)}'")
    elif msg == 0x0113:  # WM_TIMER: wp = target hwnd id
        u32.KillTimer(hwnd, wp); clear_attention(wt.HWND(wp))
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
    log("started")
    msg = wt.MSG()
    while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u32.TranslateMessage(ctypes.byref(msg)); u32.DispatchMessageW(ctypes.byref(msg))

if __name__ == "__main__":
    main()
