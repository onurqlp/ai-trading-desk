"""12 saatlik ekran kaydindan Masaustu yedek + 1 dakikalik hizlandirilmis ozet uretir.

Kullanim:
    python -m desk.make_recording_outputs --preview   # kayit surerken 1 dk onizleme
    python -m desk.make_recording_outputs --finalize  # kayit bitince tam yedek + 1 dk ozet
    python -m desk.make_recording_outputs --schedule  # 31.12.2026 01:05'e zamanla
"""

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import config as C

FFMPEG = Path(r"C:\Users\Pc\AppData\Local\Microsoft\WinGet\Links\ffmpeg.exe")
DESKTOP = Path(r"C:\Users\Pc\Desktop")
REC = C.BASE / "recordings"
TR = dt.timezone(dt.timedelta(hours=3))
FONT = r"C\:/Windows/Fonts/arial.ttf"


def _sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _duration(src):
    p = subprocess.run(
        [str(FFMPEG), "-hide_banner", "-i", str(src)], capture_output=True, text=True
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if not m:
        raise RuntimeError("süre okunamadı")
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def timelapse(src, out, target_sec=60, label="AI TRADING DESK · 12 SAAT → 1 DK"):
    dur = _duration(src)
    speed = max(1.0, dur / target_sec)
    vf = f"setpts=PTS/{speed:.4f},fps=8,scale=960:-2"
    cmd = [
        str(FFMPEG),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-vf",
        vf,
        "-an",
        "-t",
        str(target_sec),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "24",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return {
        "path": str(out),
        "exit": p.returncode,
        "bytes": out.stat().st_size if out.exists() else 0,
        "source_duration_sec": dur,
        "speed": round(speed, 1),
        "stderr": p.stderr.strip()[-400:],
    }


def highlights(src, out, target_sec=60, scene_thr=0.012, max_moments=12):
    """Hareketli/sahne degisimi yuksek anlardan 1 dk ozet."""
    scan = subprocess.run(
        [
            str(FFMPEG),
            "-hide_banner",
            "-i",
            str(src),
            "-vf",
            f"select='gt(scene,{scene_thr})',showinfo",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    times = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", scan.stderr)]
    if len(times) < 4:
        return {
            "path": str(out),
            "exit": -1,
            "reason": f"az sahne degisimi ({len(times)})",
        }
    # Zamana yayilmiş en iyi anlar
    step = max(1, len(times) // max_moments)
    picks = times[::step][:max_moments]
    clip = target_sec / len(picks)
    parts = []
    for i, t in enumerate(picks):
        part = REC / f"_hl_{i:02d}.mp4"
        vf = f"setpts=(PTS-STARTPTS)/{max(1.0, clip / 5):.3f},fps=6,scale=960:-2"
        subprocess.run(
            [
                str(FFMPEG),
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                str(max(0, t - 2)),
                "-i",
                str(src),
                "-t",
                "8",
                "-vf",
                vf,
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "24",
                "-pix_fmt",
                "yuv420p",
                str(part),
            ],
            capture_output=True,
            text=True,
        )
        if part.exists() and part.stat().st_size > 1000:
            parts.append(part)
    if not parts:
        return {"path": str(out), "exit": -1, "reason": "klip uretilemedi"}
    lst = REC / "_hl_list.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    p = subprocess.run(
        [
            str(FFMPEG),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(lst),
            "-t",
            str(target_sec),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out),
        ],
        capture_output=True,
        text=True,
    )
    for q in parts:
        q.unlink(missing_ok=True)
    return {
        "path": str(out),
        "exit": p.returncode,
        "bytes": out.stat().st_size if out.exists() else 0,
        "detected_changes": len(times),
        "picked_moments": len(parts),
        "stderr": p.stderr.strip()[-400:],
    }


def _log(entry):
    with (REC / "outputs_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def finalize(preview=False):
    REC.mkdir(parents=True, exist_ok=True)
    src = max(REC.glob("site_*_12h.mp4"), key=lambda p: p.stat().st_mtime)
    tag = "onizleme" if preview else "final"
    tl = DESKTOP / f"site_12h_1dk_{tag}.mp4"
    r1 = timelapse(src, tl)
    out = {
        "tag": tag,
        "source": str(src),
        "source_bytes": src.stat().st_size,
        "source_sha256": _sha(src),
        "timelapse": r1,
    }
    if not preview:
        backup = DESKTOP / src.name
        shutil.copy2(src, backup)
        out["desktop_backup"] = {
            "path": str(backup),
            "bytes": backup.stat().st_size,
            "sha256": _sha(backup),
        }
        out["highlights"] = highlights(src, DESKTOP / "site_12h_1dk_one_li_anlar.mp4")
    out["finished_tr"] = dt.datetime.now(TR).strftime("%Y-%m-%d %H:%M:%S TR")
    _log(out)
    return out


def schedule():
    py = C.BASE / ".venv" / "Scripts" / "python.exe"
    ps = (
        "$a=New-ScheduledTaskAction -Execute '"
        + str(py)
        + "' -Argument '-m desk.make_recording_outputs --finalize' "
        "-WorkingDirectory '" + str(C.BASE.parent) + "'; "
        "$t=New-ScheduledTaskTrigger -Once -At (Get-Date '2026-12-31 01:05:00'); "
        "$p=New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited; "
        "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit '01:00:00'; "
        "Register-ScheduledTask -TaskName 'AI_TRADING_DESK_REC_OUTPUTS' -Action $a -Trigger $t "
        "-Principal $p -Settings $s -Force | Out-Null; "
        "Get-ScheduledTask -TaskName 'AI_TRADING_DESK_REC_OUTPUTS' | Select-Object TaskName,State"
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
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--finalize", action="store_true")
    ap.add_argument("--schedule", action="store_true")
    a = ap.parse_args()
    if a.preview:
        print(json.dumps(finalize(preview=True), ensure_ascii=False, indent=2))
    if a.finalize:
        print(json.dumps(finalize(preview=False), ensure_ascii=False, indent=2))
    if a.schedule:
        print(json.dumps(schedule(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
