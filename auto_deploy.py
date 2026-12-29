"""Otomatik canlı state senkronu: live/state.json -> GitHub -> Vercel auto-deploy.

Coresp: yalnizca live/state.json dosyasini stage eder; baska hiczbir dosyaya
dokunmaz, sır/anahtar icermez. Degisim yoksa commit/push yapmaz.

Kullanim:
    python -m desk.auto_deploy           # tek senkron
"""

import datetime as dt
import hashlib
import subprocess

from . import config as C

TR = dt.timezone(dt.timedelta(hours=3))
STATE_FILE = C.LIVE / "state.json"
LAST_SHA = C.STATE / "auto_deploy_last_sha.txt"
LOG = C.STATE / "auto_deploy.log"


def _git(*args, timeout=60):
    return subprocess.run(
        ["git", "-C", str(C.BASE), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _log(msg):
    ts = dt.datetime.now(TR).strftime("%Y-%m-%d %H:%M:%S TR")
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{ts}] {msg}\n")


def sync(force=False):
    if not STATE_FILE.exists():
        return {"status": "error", "reason": "state.json missing"}
    sha = hashlib.sha256(STATE_FILE.read_bytes()).hexdigest()
    if (
        not force
        and LAST_SHA.exists()
        and LAST_SHA.read_text(encoding="utf-8").strip() == sha
    ):
        return {"status": "unchanged", "sha": sha}
    try:
        if _git("rev-parse", "--is-inside-work-tree").returncode != 0:
            return {"status": "error", "reason": "not a git worktree"}
        if _git("remote", "get-url", "origin").returncode != 0:
            return {"status": "error", "reason": "no origin remote"}
        r = _git("add", "--", "live/state.json")
        if r.returncode != 0:
            return {"status": "error", "reason": "git add failed"}
        if _git("diff", "--cached", "--quiet").returncode == 0:
            LAST_SHA.write_text(sha + "\n", encoding="utf-8")
            return {"status": "unchanged", "sha": sha}
        ts = dt.datetime.now(TR).strftime("%Y-%m-%d %H:%M:%S TR")
        r = _git("commit", "-m", f"auto: live state sync {ts}")
        if r.returncode != 0:
            return {"status": "error", "reason": "git commit failed"}
        cid = _git("rev-parse", "--short", "HEAD").stdout.strip()
        r = _git("push", "origin", "main")
        if r.returncode != 0:
            return {"status": "error", "reason": "git push failed", "commit": cid}
        LAST_SHA.write_text(sha + "\n", encoding="utf-8")
        out = {"status": "deployed", "sha": sha, "commit": cid, "tr": ts}
        _log(f"DEPLOYED commit={cid} sha={sha[:12]}")
        return out
    except Exception as e:
        out = {"status": "error", "reason": f"{type(e).__name__}: {e}"}
        _log(str(out))
        return out


def main():
    import json

    print(json.dumps(sync(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
