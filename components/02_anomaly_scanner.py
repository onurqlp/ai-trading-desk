"""Bilesen 02 — Funding, hacim, baz ve fitil anomali tarayicisi.

Kullanim:
    python -m desk.components.02_anomaly_scanner --scan

Esikler (izleme amacli, yatirim tavsiyesi degildir):
  |funding| >= %0,05/8s | hacim z-skoru >= 2,5 | |baz| >= %0,10 | 8s fitil >= 50x tamponi
"""

import argparse
import datetime as dt
import json
import math
import statistics

from .. import config as C
from .. import storage as S

TH_FUNDING = 0.0005  # %0,05 / 8s
TH_VOL_Z = 2.5
TH_BASIS = 0.0010  # %0,10
TH_WICK50 = 1 / 50 - C.MMR - 2 * C.TAKER


def _std(a):
    if len(a) < 2:
        return 0.0
    m = statistics.fmean(a)
    return math.sqrt(sum((x - m) ** 2 for x in a) / len(a))


def scan(con=None):
    own = con is None
    con = con or S.connect()
    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    found = []
    prem = {}
    try:
        for x in con.execute(
            "SELECT symbol, mark_price, index_price, last_funding_rate "
            "FROM premium_index ORDER BY ts_ms DESC"
        ).fetchall():
            if x[0] not in prem:
                prem[x[0]] = {"mark": x[1], "index": x[2], "rate": x[3]}
    except Exception:
        pass
    for sym in C.SYMBOLS:
        p = prem.get(sym)
        if p and p["rate"] is not None:
            if abs(p["rate"]) >= TH_FUNDING:
                found.append(
                    (
                        now_ms,
                        sym,
                        "FUNDING",
                        p["rate"],
                        TH_FUNDING,
                        "8s funding esik asimi",
                    )
                )
            if p["mark"] and p["index"]:
                b = (p["mark"] - p["index"]) / p["index"]
                if abs(b) >= TH_BASIS:
                    found.append(
                        (now_ms, sym, "BASIS", b, TH_BASIS, "mark/index baz sapmasi")
                    )
        rows = con.execute(
            "SELECT ts_ms, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND interval='8h' ORDER BY ts_ms DESC LIMIT 100",
            [sym],
        ).fetchall()
        if len(rows) >= 30:
            r = list(reversed(rows))
            vols = [x[5] for x in r if x[5] is not None]
            if len(vols) >= 30 and vols[-1] is not None:
                sd = _std(vols)
                z = (vols[-1] - statistics.fmean(vols)) / sd if sd else 0.0
                if z >= TH_VOL_Z:
                    found.append(
                        (int(r[-1][0]), sym, "VOLUME", z, TH_VOL_Z, "8s hacim z-skoru")
                    )
            o, h, l, c = r[-1][1:5]
            exc = max(abs(math.log(c / o)), abs(math.log(h / o)), abs(math.log(l / o)))
            if exc >= TH_WICK50:
                found.append(
                    (
                        int(r[-1][0]),
                        sym,
                        "WICK50",
                        exc,
                        TH_WICK50,
                        "50x tasfiye tamponu asimi",
                    )
                )
    for row in found:
        con.execute(
            "INSERT INTO anomalies VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING", row
        )
    if own:
        con.close()
    return [{"ts_ms": r[0], "symbol": r[1], "kind": r[2], "value": r[3]} for r in found]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    a = ap.parse_args()
    out = scan()
    S.set_state("anomalies_latest", {"count": len(out), "items": out[:20]})
    print(json.dumps({"n": len(out), "items": out[:10]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
