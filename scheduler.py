"""Zamanlayici ve orkestrator (yerel / 7-24 acik makine).

Kullanim:
    python -m desk.scheduler --once     # tek tam tur (dogrulama icin)
    python -m desk.scheduler --loop     # APScheduler ile surekli

Frekans (TR saati): 15 dk anomali, 1 sa canli veri, 02:00 arastirma, 07:00 rapor.
Telegram projesi kullanici karariyla tamamen kaldirildi; canli state.json
her turda GitHub'a otomatik senkron edilir (auto_deploy.py) -> Vercel auto-deploy.
"""

import argparse
import datetime as dt
import importlib
import json
import time

from . import auto_deploy
from . import config as C
from . import paper_strategy
from . import storage as S

TR = dt.timezone(dt.timedelta(hours=3))


MODULE_NAMES = {
    1: "market_data",
    2: "anomaly_scanner",
    3: "news_sentiment",
    4: "hypothesis_gen",
    5: "backtester",
    6: "validator",
    7: "risk_manager",
    8: "paper_trader",
    10: "daily_report",
}


def _mod(n):
    return importlib.import_module(f"desk.components.{n:02d}_{MODULE_NAMES[n]}")


def run_once(verbose=True):
    """Tek tam tur: canli veri -> anomali -> gunluk rapor + kalp atisi."""
    out = {}
    for name, fn in (
        ("market_data", lambda: _mod(1).snapshot()),
        ("anomaly_scanner", lambda: _mod(2).scan()),
        ("paper_strategy", lambda: paper_strategy.run_once()["signal"]),
        ("daily_report", lambda: _mod(10).build()[0]),
        ("state_auto_deploy", lambda: auto_deploy.sync()["status"]),
    ):
        try:
            r = fn()
            out[name] = "OK"
        except Exception as e:
            out[name] = f"ERROR: {type(e).__name__}: {e}"
    now = dt.datetime.now(TR)
    hb = {
        "utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "tr": now.strftime("%Y-%m-%d %H:%M:%S TR"),
        "results": out,
    }
    (C.STATE / "heartbeat.json").write_text(
        json.dumps(hb, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    S.set_state("scheduler_heartbeat", hb)
    if verbose:
        print(json.dumps(hb, ensure_ascii=False, indent=2))
    return hb


def run_loop():
    from apscheduler.schedulers.blocking import BlockingScheduler

    sched = BlockingScheduler(timezone=TR)
    sched.add_job(
        lambda: _mod(1).snapshot(), "interval", minutes=15, id="market_snapshot"
    )
    sched.add_job(lambda: _mod(2).scan(), "interval", minutes=15, id="anomaly_scan")
    sched.add_job(
        lambda: auto_deploy.sync(), "interval", minutes=15, id="state_auto_deploy"
    )
    sched.add_job(
        lambda: paper_strategy.run_once(), "interval", minutes=5, id="paper_strategy"
    )
    sched.add_job(run_once, "cron", hour=2, minute=0, id="night_research_prep")
    sched.add_job(
        lambda: _mod(10).build(), "cron", hour=7, minute=0, id="morning_report"
    )
    print(
        "SCHEDULER_STARTED",
        json.dumps(
            {"timezone": "Europe/Istanbul", "jobs": [j.id for j in sched.get_jobs()]}
        ),
    )
    sched.start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    a = ap.parse_args()
    if a.loop:
        run_loop()
    else:
        run_once()


if __name__ == "__main__":
    main()
