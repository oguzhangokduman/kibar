"""Three agents drive ONE window at the same instant (Kibar test 7).

Each agent has its own cua-driver session (own virtual cursor, own capture context). Every round all
three click a different sidebar element of the same window, released together by a barrier. After
the round the window's current page is read from the accessibility tree, showing whose click won.

Usage: python simul_one_app.py <socket> <log.jsonl> <pid> <hwnd> <rounds> <gap_s> <label1> <label2> <label3>
"""
import ctypes, json, re, subprocess, sys, threading, time

DRIVER = r"C:\HermesRuntime\cua-driver-0.52.0-win32-x64\cua-driver.exe"
WM_KIBAR_DRIVE = 0x8000 + 0x4B
user32 = ctypes.windll.user32
sock, log_path, pid, hwnd, rounds, gap = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), float(sys.argv[6])
labels = sys.argv[7:10]
lock = threading.Lock()


def log(**kw):
    with lock, open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 4), **kw}, ensure_ascii=False) + "\n")


def call(tool, args):
    r = subprocess.run([DRIVER, "call", "--socket", sock, tool, json.dumps(args)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stdout + r.stderr


def tokens(session):
    """Element token of each label in this session's own fresh snapshot (snapshots are per session)."""
    snap = json.loads(call("get_window_state", {"pid": pid, "window_id": hwnd, "capture_mode": "ax",
                                                 "session": session, "max_elements": 80}))
    out = {}
    for lab in labels:
        m = re.search(r"\[(\d+)\] Button \"" + re.escape(lab), snap["tree_markdown"])
        out[lab] = f"{snap['snapshot_id']}:{m.group(1)}" if m else None
    return out


def page():
    tree = json.loads(call("get_window_state", {"pid": pid, "window_id": hwnd, "capture_mode": "ax",
                                                 "session": "kibar-observer", "query": "claude.ai"}))["tree_markdown"]
    m = re.search(r'value="https://claude\.ai/([^"]+)"', tree)
    return m.group(1) if m else "?"


def notify():
    guard = user32.FindWindowW("FlashGuard", None)
    res = ctypes.c_size_t()
    return bool(guard) and bool(user32.SendMessageTimeoutW(guard, WM_KIBAR_DRIVE, ctypes.c_size_t(hwnd), 0, 2, 1500, ctypes.byref(res)))


def agent(i, rnd, barrier):
    session = f"kibar-agent-{i}"
    label = labels[(i + rnd) % 3]
    idx = tokens(session)[label]
    proc = subprocess.Popen([DRIVER, "call", "--socket", sock, "click"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    notified = notify()
    barrier.wait()
    t0 = time.perf_counter()
    sent = time.time()
    proc.stdin.write(json.dumps({"pid": pid, "window_id": hwnd, "element_token": idx, "session": session}))
    proc.stdin.close()
    out = proc.stdout.read()
    proc.wait()
    log(round=rnd, agent=i, label=label, index=idx, notified=notified, sent=sent, perf_sent=t0,
        done=time.time(), took_ms=round((time.perf_counter() - t0) * 1000), out=out.strip().replace("\n", " ")[:140])


log(event="start", page=page())
for rnd in range(rounds):
    barrier = threading.Barrier(3)
    threads = [threading.Thread(target=agent, args=(i, rnd, barrier)) for i in range(3)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    time.sleep(0.8)
    log(event="page", round=rnd, page=page())
    time.sleep(gap)
log(event="done")
