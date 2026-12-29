"""Canlı sitenin 12 saatlik ekran kaydı (Windows gdigrab / ffmpeg).

Kullanim:
    python -m desk.record_site --test       # 3 sn test kaydi
    python -m desk.record_site --record     # 12 saatlik kayit (Edge'i on plana alir)
    python -m desk.record_site --schedule   # 30 Ara 2026 13:00 TR icin gorev olustur

Notlar:
 - Ekran kilitlenmemeli ve PC uyumamali; aksi halde kilit ekrani kaydedilir/kayit bozulur.
 - Fragmented MP4 kullanilir: ani kesilmede de oynatilabilir kalir.
 - Sadece ekran kaydi; baska uygulamaya/hesaba erismez, mesaj gondermez.
"""

import argparse
import ctypes
import datetime as dt
import hashlib
import json
import subprocess
import time
from pathlib import Path

from . import config as C

FFMPEG = Path(r"C:\Users\Pc\AppData\Local\Microsoft\WinGet\Links\ffmpeg.exe")
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
REC = C.BASE / "recordings"
URL = "https://ai-trading-desk-onurqlp-7179.vercel.app/"
DURATION_SEC = 12 * 3600
TR = dt.timezone(dt.timedelta(hours=3))


def _sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _bring_edge_front():
    """Edge penceresini bulup on plana/maximize eder."""
    u = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        if not u.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(512)
        u.GetWindowTextW(hwnd, buf, 512)
        if "AI Trading Desk" in buf.value or "Canlı Altın HUD" in buf.value:
            found.append(hwnd)
        return True

    u.EnumWindows(cb, 0)
    if found:
        u.ShowWindow(found[0], 3)  # SW_MAXIMIZE
        u.SetForegroundWindow(found[0])
    return len(found)


def capture(out_path, seconds, fps=5, crf=32):
    REC.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(FFMPEG),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "gdigrab",
        "-draw_mouse",
        "0",
        "-framerate",
        str(fps),
        "-video_size",
        "1920x1080",
        "-i",
        "desktop",
        "-t",
        str(seconds),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+frag_keyframe+empty_moov+default_base_moof",
        str(out_path),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return {
        "exit": p.returncode,
        "path": str(out_path),
        "bytes": out_path.stat().st_size if out_path.exists() else 0,
        "sha256": _sha(out_path) if out_path.exists() and p.returncode == 0 else None,
        "stderr": p.stderr.strip()[-500:],
        "finished_tr": dt.datetime.now(TR).strftime("%Y-%m-%d %H:%M:%S TR"),
    }


def record_12h():
    REC.mkdir(parents=True, exist_ok=True)
    if not FFMPEG.exists():
        raise FileNotFoundError(FFMPEG)
    if EDGE.exists():
        subprocess.Popen([str(EDGE), "--new-window", "--start-fullscreen", URL])
        time.sleep(12)
    front = _bring_edge_front()
    name = "site_" + dt.datetime.now(TR).strftime("%Y-%m-%d_%H%M") + "_12h.mp4"
    out = REC / name
    res = capture(out, DURATION_SEC)
    res.update(
        {"started_edge_windows": front, "url": URL, "duration_sec": DURATION_SEC}
    )
    with (REC / "recording_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
    return res


def schedule():
    py = Path(r"C:\Users\Pc\Documents\Varsayılan Proje\desk\.venv\Scripts\python.exe")
    ps = (
        "$a=New-ScheduledTaskAction -Execute '"
        + str(py)
        + "' -Argument '-m desk.record_site --record' "
        "-WorkingDirectory '" + str(C.BASE.parent) + "'; "
        "$t=New-ScheduledTaskTrigger -Once -At (Get-Date '2026-12-30 13:00:00'); "
        "$p=New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited; "
        "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit '13:00:00' -MultipleInstances IgnoreNew; "
        "Register-ScheduledTask -TaskName 'AI_TRADING_DESK_12H_REC' -Action $a -Trigger $t "
        "-Principal $p -Settings $s -Force | Out-Null; "
        "Get-ScheduledTask -TaskName 'AI_TRADING_DESK_12H_REC' | Select-Object TaskName,State"
    )
    p = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True
    )
    return {
        "exit": p.returncode,
        "out": p.stdout.strip(),
        "err": p.stderr.strip()[-400:],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--schedule", action="store_true")
    a = ap.parse_args()
    if a.test:
        print(json.dumps(capture(C.BASE / "recordings" / "test_3s.mp4", 3), indent=2))
    if a.schedule:
        print(json.dumps(schedule(), ensure_ascii=False, indent=2))
    if a.record:
        print(json.dumps(record_12h(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
