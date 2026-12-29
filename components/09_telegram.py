"""Bilesen 09 — Telegram bildirimi (OPT-IN, son asama, salt okunur).

Kullanim:
    python -m desk.components.09_telegram --dry-run
    TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... python -m desk.components.09_telegram --send
    TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... python -m desk.components.09_telegram --send --alert "anomali ozeti"

Guvenlik:
    Yalnizca TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID env degiskenleri kullanilir;
    kodda gizli deger yoktur. Komut/emir isleme yoktur, private API yoktur,
    gercek emir yoktur. send(text) yalnizca env degiskenleri mevcutken VE
    acikca --send verildiginde cagrilir. --dry-run hicbir ag cagrisi yapmaz.

Nasil dogrulanir:
    --dry-run desk/reports/telegram_preview.md dosyasini yazar, network_calls=0
    dondurur; token/chat id olmadan --send "env_missing" verir ve HTTP istegi
    atmaz; anomaly alert gonderiminden sonra state["telegram_alert_cooldown"]
    3 saat boyunca yeni anomali gonderimini engeller.
"""

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

from .. import config as C
from .. import storage as S

PREVIEW_PATH = C.REPORTS / "telegram_preview.md"
COOLDOWN_KEY = "telegram_alert_cooldown"
COOLDOWN_SEC = 3 * 3600
TIMEOUT_SEC = 8
TELEGRAM_API = "https://api.telegram.org/bot"


def env_ready():
    """Gerekli iki env degiskeni de dolu mu? (degerleri dondurmez)"""
    return bool(
        os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")
    )


def _utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_morning(stats):
    """DuckDB tablo sayimlarindan salt okunur gunluk ozet markdown'i uretir."""
    lines = [
        "🌅 AI Trading Desk — Günlük Özet",
        f"UTC: {_utc_now()}",
        "",
        "DuckDB tablo satır sayıları:",
    ]
    if isinstance(stats, dict) and stats:
        for key in sorted(stats):
            lines.append(f"• `{key}`: {stats[key]}")
    else:
        lines.append("• henüz veri yok")
    lines.extend(
        [
            "",
            "Not: salt okunur araştırma raporu; emir/comut kabul edilmez, paper-only.",
        ]
    )
    return "\n".join(lines)


def _read_cooldown():
    """state['telegram_alert_cooldown'] kaydindan son gonderim epoch'unu okur."""
    try:
        with S.connect() as con:
            row = con.execute(
                "SELECT value_json FROM state WHERE key = ?", [COOLDOWN_KEY]
            ).fetchone()
        if not row or not row[0]:
            return None
        val = json.loads(row[0])
        if isinstance(val, dict):
            ts = val.get("last_sent_epoch") or val.get("epoch")
            return float(ts) if ts is not None else None
        return float(val)
    except (TypeError, ValueError, OSError, Exception):
        return None


def cooldown_remaining(now=None):
    """Anomali alerti icin kalan cooldown saniyesi (0 = gonderilebilir)."""
    last = _read_cooldown()
    if last is None:
        return 0
    now = time.time() if now is None else float(now)
    return max(0, int(COOLDOWN_SEC - (now - last)))


def cooldown_active(now=None):
    return cooldown_remaining(now) > 0


def mark_alert_sent(now=None):
    """Anomali alerti gonderildikten sonra 3 saatlik cooldown kaydini yazar."""
    now = time.time() if now is None else float(now)
    record = {
        "last_sent_epoch": now,
        "last_sent_utc": dt.datetime.fromtimestamp(now, tz=dt.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "cooldown_sec": COOLDOWN_SEC,
    }
    S.set_state(COOLDOWN_KEY, record)
    return record


def send(text):
    """Opt-in Telegram POST. Env yoksa ag cagrisi YAPMAZ."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return {"ok": False, "sent": False, "reason": "env_missing"}
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": str(text)[:4096],
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{TELEGRAM_API}{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as r:
            body = json.load(r)
        ok = bool(body.get("ok"))
        return {"ok": ok, "sent": ok, "reason": "sent" if ok else "telegram_error"}
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        OSError,
        ValueError,
        TypeError,
    ) as exc:
        # Hata mesajina token'li URL yazilmaz.
        return {
            "ok": False,
            "sent": False,
            "reason": f"network_error:{type(exc).__name__}",
        }


def maybe_send_alert(text, send_flag=False, now=None):
    """Anomali alerti: opt-in + env + 3 saat cooldown kontrolu."""
    remaining = cooldown_remaining(now)
    if remaining > 0:
        return {"sent": False, "reason": "cooldown", "remaining_sec": remaining}
    if not send_flag:
        return {"sent": False, "reason": "opt_in_required"}
    if not env_ready():
        return {"sent": False, "reason": "env_missing"}
    result = send(text)
    if result.get("sent"):
        mark_alert_sent(now)
        result["cooldown_sec"] = COOLDOWN_SEC
    return result


def write_preview(stats=None):
    """--dry-run onizlemesini desk/reports/telegram_preview.md yazar (ag yok)."""
    if stats is None:
        try:
            stats = S.stats()
        except Exception:
            stats = {}
    body = format_morning(stats)
    preview = "\n".join(
        [
            "<!-- TELEGRAM DRY-RUN ONIZLEME: hicbir ag cagrisi yapilmadi -->",
            body,
            "",
            "---",
            f"OPT-IN: env_ready={env_ready()} | cooldown_active={cooldown_active()} "
            f"| cooldown_key={COOLDOWN_KEY} ({COOLDOWN_SEC // 3600} saat)",
            "Bu dosya yalnizca onizlemedir; canli gonderim icin env + --send gerekir.",
        ]
    )
    C.REPORTS.mkdir(parents=True, exist_ok=True)
    PREVIEW_PATH.write_text(preview + "\n", encoding="utf-8")
    return preview


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="OPT-IN read-only Telegram notifier")
    ap.add_argument(
        "--dry-run", action="store_true", help="onizleme yazar, ag cagrisi yapmaz"
    )
    ap.add_argument("--send", action="store_true", help="acik opt-in: env varsa gonder")
    ap.add_argument("--alert", default=None, help="anomali metni (cooldown'a tabi)")
    ap.add_argument("--morning", action="store_true", help="gunluk ozet metni")
    a = ap.parse_args()

    if a.send:
        if not env_ready():
            print(
                json.dumps(
                    {
                        "sent": False,
                        "reason": "env_missing",
                        "note": "TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID gerekli",
                        "network_calls": 0,
                    },
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return
        text = a.alert or format_morning(S.stats())
        out = maybe_send_alert(text, send_flag=True)
        print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
        return

    # Varsayilan davranis ve --dry-run: kesinlikle ag yok.
    preview = write_preview()
    print(
        json.dumps(
            {
                "dry_run": True,
                "preview_path": str(PREVIEW_PATH),
                "chars": len(preview),
                "network_calls": 0,
                "env_ready": env_ready(),
                "cooldown_active": cooldown_active(),
                "commands_enabled": False,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
