"""Test prompter + listener for Kibar.

Shows step-by-step instructions in a small always-on-top window that never takes focus
(WS_EX_NOACTIVATE), and logs the user's real held buttons/keys with timestamps so the agent's
input_arbiter log can be matched against them afterwards.

Usage: pyw -3 prompter.py <log.jsonl> [scenario] [monitor]
  scenario: 1 (Calculator test) or 2 (Claude test); default 2
  monitor:  "secondary" (default: top-left of the first non-primary monitor) or "primary"
"""
import ctypes
import ctypes.wintypes as wt
import json
import sys
import time
import tkinter as tk

ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixel coordinates on mixed-DPI setups

LOG = sys.argv[1] if len(sys.argv) > 1 else "prompter.jsonl"
SCENARIO = sys.argv[2] if len(sys.argv) > 2 else "2"
MONITOR = sys.argv[3] if len(sys.argv) > 3 else "secondary"

SCENARIOS = {
    "1": [
        (8, "Hazırlan", "Obsidian'da içinde yazı olan bir not aç.\nBu pencereye tıklama, sadece oku."),
        (7, "SEÇ ve BASILI TUT", "Fareyle bir yazıyı seçmeye başla.\nSol tuşu BIRAKMA."),
        (4, "BIRAK", "Fare tuşunu bırak."),
        (7, "Tekrar SEÇ ve BASILI TUT", "Başka bir yazıyı seç, tuşu BIRAKMA."),
        (4, "BIRAK", "Fare tuşunu bırak."),
        (20, "Durmadan YAZ", "Obsidian notuna hızlıca yazı yaz."),
        (15, "YAZ + arada TIKLA", "Yazmaya devam et, arada notta\nbir yere tıkla ya da kısa sürükle."),
        (0, "BİTTİ", "Dur. Hermes sohbetine dön ve\ngördüklerini yaz."),
    ],
    "2": [
        (8, "Hazırlan", "Obsidian'da bir not aç, imleci notun\nEN SONUNA koy (boş satır)."),
        (7, "SEÇ ve BASILI TUT", "Notta bir yazıyı fareyle seç.\nSol tuşu BIRAKMA. Yazı YAZMA."),
        (4, "BIRAK + sona tıkla", "Fare tuşunu bırak, notun en sonuna\ntıkla (seçim kalksın)."),
        (7, "Tekrar SEÇ ve BASILI TUT", "Başka bir yazıyı seç, BIRAKMA."),
        (4, "BIRAK + sona tıkla", "Bırak, notun en sonuna tıkla.\nSeçili yazı kalmasın."),
        (20, "Sadece YAZ", "Notun sonuna durmadan yaz:\n'kibar test 1 2 3 ...' (seçim YOK)"),
        (12, "Fareyle SÜRÜKLE", "Yazmayı bırak. Notta fareyle\nbirkaç kez basılı sürükle-bırak yap."),
        (0, "BİTTİ", "Dur. Hermes sohbetine dön ve\ngördüklerini yaz."),
    ],
    "3": [
        (8, "Hazırlan", "Hermes'te kal. Ajan Claude'a\ntıklamaya başlıyor."),
        (12, "Bekle, izle", "Hermes'te kal, görev çubuğunu izle.\nAçılırsa veya turuncu yanarsa not et."),
        (6, "Claude'a TIKLA", "Şimdi Claude penceresinin içine\nbir kez tıkla ve bak."),
        (6, "Hermes'e DÖN", "Şimdi Hermes penceresine tıkla."),
        (20, "Bekle, izle", "Hermes'te kal, görev çubuğunu izle.\nAjan Claude'a tıklamaya devam ediyor."),
        (0, "BİTTİ", "Dur. Hermes'e gördüklerini yaz."),
    ],
    "4": [
        (6, "Hazırlan", "Hermes'te kal. Ajan birazdan Codex,\nClaude ve Antigravity'ye sırayla tıklayacak."),
        (45, "İzle", "Hermes'te kal, görev çubuğunu izle.\nAçılırsa ya da turuncu görürsen not et.\nİstersen yazı yaz, normal çalış."),
        (0, "BİTTİ", "Dur. Hermes'e gördüklerini yaz."),
    ],
    "5": [
        (6, "Hazırlan", "Yapışkan notlarda kal. Birazdan 3 ajan\naynı anda Claude'da çalışacak (3 imleç)."),
        (24, "Çalış ve izle", "Yapışkan notlarda yazmaya devam et.\nClaude'daki imleçleri izle."),
        (14, "Sen de katıl", "Claude'a tıkla, sol menüden bir öğeye bas.\nSonra yapışkan notlara dön."),
        (14, "İzle", "Yapışkan notlarda devam et.\nGörev çubuğunu ve imleçleri izle."),
        (0, "BİTTİ", "Dur. Hermes'e gördüklerini yaz."),
    ],
    "6": [
        (6, "Hazırlan", "Yapışkan notlara dön ve orada kal.\n3 ajan birazdan bir formu birlikte dolduracak."),
        (22, "Çalış ve izle", "Yapışkan notlarda yazmaya devam et.\nFormun nasıl dolduğunu göz ucuyla izle."),
        (0, "BİTTİ", "Dur. Hermes'e gördüklerini yaz."),
    ],
}
STEPS = SCENARIOS.get(SCENARIO, SCENARIOS["2"])

user32 = ctypes.windll.user32
user32.GetAsyncKeyState.restype = ctypes.c_short
KEYS = [vk for vk in range(0x01, 0xFF) if vk not in (0x07, 0x0A, 0x0B, 0x5E)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def monitor_origin(which: str) -> tuple[int, int]:
    found: list[tuple[int, int, bool]] = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(hmon, _dc, _rc, _lp):
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        found.append((mi.rcWork.left, mi.rcWork.top, bool(mi.dwFlags & 1)))
        return True

    user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    want_primary = which == "primary"
    for left, top, primary in found:
        if primary == want_primary:
            return left, top
    return (found[0][0], found[0][1]) if found else (0, 0)


def log(event, **kw):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 3), "event": event, **kw}, ensure_ascii=False) + "\n")


root = tk.Tk()
root.overrideredirect(True)
root.attributes("-topmost", True)
root.attributes("-alpha", 0.93)
w, h = 480, 200
x0, y0 = monitor_origin(MONITOR)
root.geometry(f"{w}x{h}+{x0 + 16}+{y0 + 16}")
root.configure(bg="#1e1e2e")
title = tk.Label(root, font=("Segoe UI", 20, "bold"), fg="#f9e2af", bg="#1e1e2e")
body = tk.Label(root, font=("Segoe UI", 12), fg="#cdd6f4", bg="#1e1e2e", justify="left")
timer = tk.Label(root, font=("Segoe UI", 11), fg="#a6adc8", bg="#1e1e2e")
held_lbl = tk.Label(root, font=("Segoe UI", 10), fg="#94e2d5", bg="#1e1e2e")
for wdg in (title, body, timer, held_lbl):
    wdg.pack(anchor="w", padx=16)
title.pack_configure(pady=(12, 2))

root.update_idletasks()
hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
style = user32.GetWindowLongW(hwnd, -20)
user32.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x00000080)  # NOACTIVATE | TOOLWINDOW

index = -1
step_end = 0.0
held_now = False


def next_step() -> None:
    global index, step_end
    index += 1
    if index >= len(STEPS):
        return
    secs, t, b = STEPS[index]
    title.config(text=f"{index}/{len(STEPS) - 1}  {t}")
    body.config(text=b)
    step_end = time.time() + secs
    log("step", index=index, title=t, seconds=secs)


def tick() -> None:
    global held_now
    held = any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in KEYS)
    if held != held_now:
        held_now = held
        log("held" if held else "released")
    held_lbl.config(text="● basılı" if held else "○ serbest")
    secs = STEPS[index][0]
    left = step_end - time.time()
    if secs and left <= 0:
        next_step()
    elif secs:
        timer.config(text=f"{left:4.1f} sn")
    else:
        timer.config(text="")
        if left < -20:
            log("exit")
            root.destroy()
            return
    root.after(15, tick)


log("start", scenario=SCENARIO, monitor=MONITOR, origin=[x0, y0])
next_step()
root.after(15, tick)
root.mainloop()
