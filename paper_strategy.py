"""Kaldiraçsız, kasa güvenli otomatik paper strateji (gerçek 1 dk EMA kesişimi).

Kurallar:
 - Long-only, kaldıraç YOK, borç YOK; işlem başına en fazla kasanın %10'u.
 - Sinyal yalnızca gerçek Binance açık 1 dk mumlarından (EMA8 / EMA21).
 - Emir fiyatı gerçek açık markPrice; komisyon %0,05; risk + nakit kapısı paper_wallet'de.
 - Gerçek emir/fonlu hesap/private API YOK; kâr da zarar da dürürüst kaydedilir.

Kullanim:
    python -m desk.paper_strategy --once
"""

import argparse
import datetime as dt
import json

from . import config as C
from . import paper_wallet as W
from . import storage as S

SYMBOL = "BTCUSDT"
MAX_ALLOC = 0.10  # kasanın %10'u / alım
MAX_EXPOSURE = 0.15  # toplam pozisyon / kasa varlığı üst sınırı
TR = dt.timezone(dt.timedelta(hours=3))


def ema(vals, period):
    k = 2.0 / (period + 1)
    out = vals[0]
    for v in vals[1:]:
        out = out * (1 - k) + v * k
    return out


def signal_from_klines(klines):
    """Gerçek 1 dk EMA8/EMA21 yönü (durum tabanlı; 5 dk döngüde kesişim kaçmaz)."""
    if not klines or len(klines) < 25:
        return None
    closes = [float(k[4]) for k in klines]
    now8, now21 = ema(closes, 8), ema(closes, 21)
    if now8 > now21:
        return "BUY"
    if now8 < now21:
        return "SELL"
    return "HOLD"


def run_once(prices=None, klines=None, con=None):
    own = con is None
    con = con or S.connect()
    state = W.snapshot(con=con)
    try:
        if klines is None:
            klines = W._market().fetch_klines(SYMBOL, "1m", 40)
        if prices is None:
            prices = W.live_prices()
        sig = signal_from_klines(klines)
        mark = prices.get(SYMBOL)
        action = {
            "ts_tr": dt.datetime.now(TR).strftime("%Y-%m-%d %H:%M:%S TR"),
            "symbol": SYMBOL,
            "signal": sig,
            "mark": mark,
            "equity_before": state["equity"],
        }
        pos = next((p for p in state["positions"] if p["symbol"] == SYMBOL), None)
        if sig == "BUY" and mark and not pos:
            qty = state["cash"] * MAX_ALLOC / mark
            res = W.buy(SYMBOL, qty, prices=prices, con=con)
            action["order"] = res
        elif sig == "SELL" and mark and pos:
            res = W.sell(SYMBOL, pos["qty"], prices=prices, con=con)
            action["order"] = res
        else:
            action["order"] = {"status": "NOOP"}
        action["equity_after"] = W.snapshot(prices=prices, con=con)["equity"]
        S.set_state("paper_strategy", action)
        if own:
            con.close()
        return action
    except Exception as e:
        out = {
            "ts_tr": dt.datetime.now(TR).strftime("%Y-%m-%d %H:%M:%S TR"),
            "signal": "SKIP",
            "reason": f"{type(e).__name__}: {e}",
        }
        S.set_state("paper_strategy", out)
        if own:
            con.close()
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    print(json.dumps(run_once(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
