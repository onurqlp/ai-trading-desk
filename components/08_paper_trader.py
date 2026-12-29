"""Bilesen 08 — Paper trading simulasyonu (gerçek emir YOK).

Akis: Sinyal -> 07_risk_manager kontrolu -> simule fill -> paper_orders kaydi.
Bu modulde apiKey, secret, create_order veya herhangi bir private endpoint yoktur.

Kullanim:
    python -m desk.components.08_paper_trader --demo
"""

import argparse
import json
import time
import uuid

from .. import config as C
from .. import storage as S


def _risk():
    import importlib

    return importlib.import_module("desk.components.07_risk_manager")


def _exposure_and_pnl(con):
    rows = con.execute("SELECT qty*price, pnl FROM paper_orders").fetchall()
    exposure = sum(r[0] for r in rows if r[0])
    daily_pnl = sum(r[1] or 0 for r in rows)
    return exposure, daily_pnl


def submit(symbol, side, qty, price, con=None, note="paper simulation"):
    """Simule emir; risk reddederse kayit tutulmaz ve rejected dondurulur."""
    own = con is None
    con = con or S.connect()
    notional = abs(qty) * price
    exposure, daily_pnl = _exposure_and_pnl(con)
    ok, reason = _risk().check(
        notional, exposure, daily_pnl, data_age_sec=0, price_ok=price > 0
    )
    if not ok:
        if own:
            con.close()
        return {"status": "REJECTED", "reason": reason, "notional": notional}
    fee = notional * C.TAKER
    oid = "PAPER-" + uuid.uuid4().hex[:10]
    now_ms = int(time.time() * 1000)
    con.execute(
        "INSERT INTO paper_orders VALUES (?,?,?,?,?,?,?,?,?,?)",
        (oid, now_ms, symbol, side, qty, price, fee, "FILLED_PAPER", 0.0, note),
    )
    if own:
        con.close()
    return {
        "id": oid,
        "status": "FILLED_PAPER",
        "notional": notional,
        "fee": fee,
        "reason": reason,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="kucuk simule emir ekle")
    a = ap.parse_args()
    if a.demo:
        print(json.dumps(submit("BTCUSDT", "BUY", 0.002, 48000.0), indent=2))


if __name__ == "__main__":
    main()
