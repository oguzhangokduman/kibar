"""Three agents fill one form together, a fourth checks and saves (Kibar test 8).

Each agent has its own cua-driver session and owns one section of the form. Per round all three
write their next field at the same instant (barrier) through UIA ValuePattern (no focus, no cursor).
Then a coordinator re-reads every field from the accessibility tree, compares it with the plan,
presses Kaydet and reads the page's own result line and event log (page-side arrival times).

Usage: python simul_form.py <socket> <log.jsonl> <pid> <hwnd> <gap_s>
"""
import ctypes, json, re, subprocess, sys, threading, time

DRIVER = r"C:\HermesRuntime\cua-driver-0.52.0-win32-x64\cua-driver.exe"
sock, log_path, pid, hwnd, gap = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), float(sys.argv[5])
PLAN = {
    1: [("Ad soyad", "Ayşe Yılmaz"), ("Telefon", "0532 000 00 00"), ("E-posta", "ayse@ornek.com"), ("Müşteri notu", "Pazartesi aranacak")],
    2: [("İl", "İzmir"), ("İlçe", "Karşıyaka"), ("Sokak", "Atatürk Cad. 12"), ("Posta kodu", "35540")],
    3: [("Ürün", "Lina köşe takımı"), ("Adet", "1"), ("Fiyat", "48500"), ("Teslim tarihi", "20.12.2026")],
}
lock = threading.Lock()


def log(**kw):
    with lock, open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 4), **kw}, ensure_ascii=False) + "\n")


def call(tool, args):
    r = subprocess.run([DRIVER, "call", "--socket", sock, tool, json.dumps(args, ensure_ascii=False)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout + r.stderr


def snapshot(session):
    return json.loads(call("get_window_state", {"pid": pid, "window_id": hwnd, "capture_mode": "ax",
                                                 "session": session, "max_elements": 120}))


def find(tree, role, label):
    m = re.search(r'\[(\d+)\] ' + role + r' "' + re.escape(label) + r'"(?: \[value="([^"]*)")?', tree)
    return (int(m.group(1)), m.group(2) or "") if m else (None, None)


def notify():
    user32 = ctypes.windll.user32
    guard = user32.FindWindowW("FlashGuard", None)
    res = ctypes.c_size_t()
    return bool(guard) and bool(user32.SendMessageTimeoutW(guard, 0x804B, ctypes.c_size_t(hwnd), 0, 2, 1500, ctypes.byref(res)))


def agent(n, k, barrier):
    session = f"kibar-form-{n}"
    label, value = PLAN[n][k]
    snap = snapshot(session)
    idx, _ = find(snap["tree_markdown"], "Edit", label)
    args = {"pid": pid, "window_id": hwnd, "element_token": f"{snap['snapshot_id']}:{idx}", "value": value, "session": session}
    proc = subprocess.Popen([DRIVER, "call", "--socket", sock, "set_value"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    notify()
    barrier.wait()
    sent = time.time()
    proc.stdin.write(json.dumps(args, ensure_ascii=False))
    proc.stdin.close()
    out = proc.stdout.read()
    proc.wait()
    log(round=k, agent=n, field=label, sent=sent, done=time.time(), ok='"effect"' in out, out=out.strip().replace("\n", " ")[:120])


log(event="start")
for k in range(4):
    barrier = threading.Barrier(3)
    threads = [threading.Thread(target=agent, args=(n, k, barrier)) for n in (1, 2, 3)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    time.sleep(gap)

# Coordinator: verify every field from the live accessibility tree, then save.
snap = snapshot("kibar-form-coordinator")
tree = snap["tree_markdown"]
check = {label: (find(tree, "Edit", label)[1], want) for n in PLAN for label, want in PLAN[n]}
wrong = {label: got for label, (got, want) in check.items() if got != want}
log(event="verify", correct=len(check) - len(wrong), total=len(check), wrong=wrong)
idx, _ = find(tree, "Button", "Kaydet")
notify()
call("click", {"pid": pid, "window_id": hwnd, "element_token": f"{snap['snapshot_id']}:{idx}", "session": "kibar-form-coordinator"})
time.sleep(0.8)
tree = snapshot("kibar-form-coordinator")["tree_markdown"]
result = re.search(r'Text "(Kaydedildi[^"]*)"', tree)
page_log = find(tree, "Edit", "Olay kaydı")[1]
log(event="saved", result=result.group(1) if result else None, page_log=page_log)
log(event="done")
