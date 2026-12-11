"""Fire background clicks into several windows at the same instant (Kibar concurrency test).

Each target gets its own thread and a pre-started `cua-driver call click` process that waits on
stdin. All threads meet at a barrier, then write their JSON at once, so the clicks leave within a
few ms of each other. Before each round every thread first tells flash_guard which window it is
about to drive (the same synchronous message Hermes' computer_use sends).

Usage: python simul_click.py <socket> <log.jsonl> <rounds> <gap_s> <pid:hwnd:x1,y1:x2,y2> ...
"""
import ctypes
import json
import subprocess
import sys
import threading
import time

DRIVER = r"C:\HermesRuntime\cua-driver-0.52.0-win32-x64\cua-driver.exe"
WM_KIBAR_DRIVE = 0x8000 + 0x4B
user32 = ctypes.windll.user32

sock, log_path, rounds, gap = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
targets = []
for spec in sys.argv[5:]:
    pid, hwnd, a, b = spec.split(":")
    targets.append({"pid": int(pid), "hwnd": int(hwnd),
                    "points": [tuple(int(v) for v in a.split(",")), tuple(int(v) for v in b.split(","))]})

lock = threading.Lock()


def log(**kw):
    with lock, open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 4), **kw}) + "\n")


def notify(hwnd):
    guard = user32.FindWindowW("FlashGuard", None)
    if not guard:
        return False
    res = ctypes.c_size_t()
    return bool(user32.SendMessageTimeoutW(guard, WM_KIBAR_DRIVE, ctypes.c_size_t(hwnd), 0, 2, 1500, ctypes.byref(res)))


def worker(i, tgt, barrier, rnd):
    x, y = tgt["points"][rnd % 2]
    proc = subprocess.Popen([DRIVER, "call", "--socket", sock, "click"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    notified = notify(tgt["hwnd"])
    barrier.wait()
    t_send = time.perf_counter()
    wall = time.time()
    proc.stdin.write(json.dumps({"pid": tgt["pid"], "window_id": tgt["hwnd"], "x": x, "y": y,
                                 "session": f"kibar-{i}"}))
    proc.stdin.close()
    out = proc.stdout.read()
    proc.wait()
    log(round=rnd, target=i, pid=tgt["pid"], hwnd=tgt["hwnd"], notified=notified, sent=wall,
        perf_sent=t_send, took_ms=round((time.perf_counter() - t_send) * 1000), ok='"ok"' in out or "Posted" in out
        or "nvoke" in out, out=out.strip()[:160])


# The driver refuses pixel clicks on a window this session has not read yet: one capture per target.
for i, tgt in enumerate(targets):
    subprocess.run([DRIVER, "call", "--socket", sock, "get_window_state",
                    json.dumps({"pid": tgt["pid"], "window_id": tgt["hwnd"], "capture_mode": "ax", "session": f"kibar-{i}"})],
                   capture_output=True, text=True)
log(event="captured")

for rnd in range(rounds):
    barrier = threading.Barrier(len(targets))
    threads = [threading.Thread(target=worker, args=(i, t, barrier, rnd)) for i, t in enumerate(targets)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    time.sleep(gap)
log(event="done")
