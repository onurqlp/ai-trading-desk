"""Sahte kasa (paper-only): $100 ile baslar, gerçek açık fiyattan değerlenir.

Kurallar:
 - Gerçek emir YOK, fonlu hesap YOK, private API YOK.
 - Alım/satım yalnızca 07_risk_manager + nakit yeterliliğinden geçerse kaydedilir.
 - Komisyon C.TAKER (%0,05) her işlemde düşülür; PnL uydurulmaz.
 - Fiyat kaynağı: Binance açık /fapi/v1/premiumIndex (public markPrice).

Kullanim:
    python -m desk.paper_wallet --init            # $100 ile baslat (idempotent)
    python -m desk.paper_wallet --status          # canlı mark-to-market
    python -m desk.paper_wallet --buy BTCUSDT 0.0003
    python -m desk.paper_wallet --sell BTCUSDT 0.0003
"""

import argparse
import datetime as dt
import importlib
import json
import uuid

from . import config as C
from . import storage as S

WALLET_ID = "PAPER-USD-100"
STARTING_CASH = 100.0
TR = dt.timezone(dt.timedelta(hours=3))
_risk = lambda: importlib.import_module("desk.components.07_risk_manager")
_market = lambda: importlib.import_module("desk.components.01_market_data")


def _now():
    return dt.datetime.now(TR).strftime("%Y-%m-%d %H:%M:%S TR")


def live_prices():
    """Yalnızca açık markPrice; hata durumunda boş dict (uydurma fiyat yok)."""
    try:
        return {
            x["symbol"]: float(x["markPrice"]) for x in _market().fetch_premium_index()
        }
    except Exception:
        return {}


def init(starting_cash=STARTING_CASH, con=None):
    own = con is None
    con = con or S.connect()
    row = con.execute(
        "SELECT starting_cash, cash FROM paper_wallet WHERE id=?", [WALLET_ID]
    ).fetchone()
    if row is None:
        con.execute(
            "INSERT INTO paper_wallet VALUES (?,?,?,?,?)",
            (WALLET_ID, "USD", float(starting_cash), float(starting_cash), _now()),
        )
    res = snapshot(con=con)
    if own:
        con.close()
    return res


def _cash(con):
    r = con.execute(
        "SELECT starting_cash, cash FROM paper_wallet WHERE id=?", [WALLET_ID]
    ).fetchone()
    if r is None:
        raise RuntimeError("sahte kasa henüz başlatılmadı: --init")
    return r[0], r[1]


def _exposure(con):
    return con.execute(
        "SELECT coalesce(sum(qty*avg_price),0) FROM paper_positions"
    ).fetchone()[0]


def snapshot(prices=None, con=None):
    own = con is None
    con = con or S.connect()
    start, cash = _cash(con)
    marks = prices if prices is not None else live_prices()
    pos = []
    mv = 0.0
    for sym, qty, avg in con.execute(
        "SELECT symbol, qty, avg_price FROM paper_positions ORDER BY symbol"
    ).fetchall():
        px = marks.get(sym)
        val = qty * px if px is not None else None
        pnl = (px - avg) * qty if px is not None else None
        if val is not None:
            mv += val
        pos.append(
            {
                "symbol": sym,
                "qty": qty,
                "avg_price": avg,
                "mark": px,
                "value": val,
                "unrealized_pnl": pnl,
            }
        )
    equity = cash + mv if all(p["mark"] is not None for p in pos) else None
    realized = con.execute(
        "SELECT coalesce(sum(realized_pnl),0) FROM paper_trades"
    ).fetchone()[0]
    n_trades = con.execute("SELECT count(*) FROM paper_trades").fetchone()[0]
    out = {
        "wallet": WALLET_ID,
        "paper_only": True,
        "base": "USD",
        "starting_cash": start,
        "cash": round(cash, 4),
        "positions": pos,
        "market_value": round(mv, 4) if equity is not None else None,
        "equity": round(equity, 4) if equity is not None else None,
        "total_pnl": round(equity - start, 4) if equity is not None else None,
        "total_pnl_pct": round((equity / start - 1) * 100, 4)
        if equity is not None
        else None,
        "realized_pnl": round(realized, 4),
        "n_trades": n_trades,
        "updated_tr": _now(),
    }
    S.set_state("paper_wallet", out)
    if own:
        con.close()
    return out


def _record(con, symbol, side, qty, price, fee, cash_after, realized_pnl, now_ms):
    con.execute(
        "INSERT INTO paper_trades VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            "WT-" + uuid.uuid4().hex[:10],
            now_ms,
            symbol,
            side,
            qty,
            price,
            fee,
            cash_after,
            realized_pnl,
            "paper simulation · gerçek emir yok",
        ),
    )


def buy(symbol, qty, price=None, prices=None, con=None):
    own = con is None
    con = con or S.connect()
    start, cash = _cash(con)
    marks = prices if prices is not None else live_prices()
    px = marks.get(symbol) if price is None else float(price)
    if px is None or px <= 0:
        return {"status": "REJECTED", "reason": "canlı fiyat doğrulanamadı"}
    qty = float(qty)
    notional = qty * px
    fee = notional * C.TAKER
    ok, reason = _risk().check(
        notional, _exposure(con), 0.0, data_age_sec=0, price_ok=True
    )
    if not ok:
        return {"status": "REJECTED", "reason": reason}
    if notional + fee > cash + 1e-9:
        return {
            "status": "REJECTED",
            "reason": "sahte kasa nakdi yetersiz",
            "need": round(notional + fee, 2),
            "cash": round(cash, 2),
        }
    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    cash_after = cash - notional - fee
    con.execute("UPDATE paper_wallet SET cash=? WHERE id=?", (cash_after, WALLET_ID))
    row = con.execute(
        "SELECT qty, avg_price FROM paper_positions WHERE symbol=?", [symbol]
    ).fetchone()
    if row:
        new_qty = row[0] + qty
        avg = (row[0] * row[1] + notional) / new_qty
        con.execute(
            "UPDATE paper_positions SET qty=?, avg_price=? WHERE symbol=?",
            (new_qty, avg, symbol),
        )
    else:
        con.execute(
            "INSERT INTO paper_positions VALUES (?,?,?,?)", (symbol, qty, px, _now())
        )
    _record(con, symbol, "BUY", qty, px, fee, cash_after, 0.0, now_ms)
    res = {
        "status": "FILLED_PAPER",
        "symbol": symbol,
        "side": "BUY",
        "qty": qty,
        "price": px,
        "notional": round(notional, 4),
        "fee": round(fee, 4),
        "cash_after": round(cash_after, 4),
    }
    if own:
        con.close()
    return res


def sell(symbol, qty, price=None, prices=None, con=None):
    own = con is None
    con = con or S.connect()
    start, cash = _cash(con)
    marks = prices if prices is not None else live_prices()
    px = marks.get(symbol) if price is None else float(price)
    if px is None or px <= 0:
        return {"status": "REJECTED", "reason": "canlı fiyat doğrulanamadı"}
    qty = float(qty)
    row = con.execute(
        "SELECT qty, avg_price FROM paper_positions WHERE symbol=?", [symbol]
    ).fetchone()
    if row is None or qty > row[0] + 1e-9:
        return {"status": "REJECTED", "reason": "yeterli sahte pozisyon yok"}
    notional = qty * px
    fee = notional * C.TAKER
    realized = qty * (px - row[1]) - fee
    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    cash_after = cash + notional - fee
    con.execute("UPDATE paper_wallet SET cash=? WHERE id=?", (cash_after, WALLET_ID))
    rem = row[0] - qty
    if rem <= 1e-9:
        con.execute("DELETE FROM paper_positions WHERE symbol=?", [symbol])
    else:
        con.execute("UPDATE paper_positions SET qty=? WHERE symbol=?", (rem, symbol))
    _record(con, symbol, "SELL", qty, px, fee, cash_after, realized, now_ms)
    res = {
        "status": "FILLED_PAPER",
        "symbol": symbol,
        "side": "SELL",
        "qty": qty,
        "price": px,
        "notional": round(notional, 4),
        "fee": round(fee, 4),
        "realized_pnl": round(realized, 4),
        "cash_after": round(cash_after, 4),
    }
    if own:
        con.close()
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--buy", nargs=2, metavar=("SYMBOL", "QTY"))
    ap.add_argument("--sell", nargs=2, metavar=("SYMBOL", "QTY"))
    a = ap.parse_args()
    if a.init:
        print(json.dumps(init(), ensure_ascii=False, indent=2))
    if a.buy:
        print(json.dumps(buy(a.buy[0], float(a.buy[1])), ensure_ascii=False, indent=2))
    if a.sell:
        print(
            json.dumps(sell(a.sell[0], float(a.sell[1])), ensure_ascii=False, indent=2)
        )
    if a.status or a.buy or a.sell:
        print(json.dumps(snapshot(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
