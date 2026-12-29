"""Bilesen 01 — Tarihsel ve canli piyasa verisi (yalnizca acik/public uclar).

Kullanim:
    python -m desk.components.01_market_data --snapshot
    python -m desk.components.01_market_data --backfill-funding

Guvenlik: apiKey/secret kullanilmaz; yalnizca /fapi/v1/*, OKX /public/*, Bybit /market/*.
"""

import argparse
import datetime as dt
import json
import time
import urllib.request

from .. import config as C
from .. import storage as S

SESSION_HEADERS = {"User-Agent": "ai-trading-desk/1.0 (public-data-only)"}


def get(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers=SESSION_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status}: {url}")
        return json.load(r)


def ccxt_public():
    """Opsiyonel CCXT istemcisi — anahtar YOK, rate limit acik."""
    import ccxt

    return ccxt.binance({"enableRateLimit": True, "options": {"defaultType": "swap"}})


def fetch_klines(
    symbol="BTCUSDT", interval="8h", limit=500, start_ms=None, end_ms=None
):
    q = f"symbol={symbol}&interval={interval}&limit={limit}"
    if start_ms:
        q += f"&startTime={int(start_ms)}"
    if end_ms:
        q += f"&endTime={int(end_ms)}"
    return get(C.FAPI + "klines?" + q)


def fetch_funding(symbol="BTCUSDT", limit=1000, start_ms=None, end_ms=None):
    q = f"symbol={symbol}&limit={limit}"
    if start_ms:
        q += f"&startTime={int(start_ms)}"
    if end_ms:
        q += f"&endTime={int(end_ms)}"
    return get(C.FAPI + "fundingRate?" + q)


def fetch_premium_index():
    return get(C.FAPI + "premiumIndex")


def fetch_adl():
    return get(C.FAPI + "symbolAdlRisk")


def fetch_okx_funding(symbol="BTCUSDT"):
    inst = symbol.replace("USDT", "") + "-USDT-SWAP"
    return get(C.OKX + "funding-rate?instId=" + inst)


def fetch_bybit_tickers():
    return get(C.BYBIT + "tickers?category=linear")


def snapshot(con=None):
    """Canli anlik goruntuyu DuckDB'ye yazar ve ozet dondurur."""
    own = con is None
    con = con or S.connect()
    now_ms = int(time.time() * 1000)
    prem = fetch_premium_index()
    adl = fetch_adl()
    bybit = fetch_bybit_tickers()
    okx = {}
    for sym in C.SYMBOLS:
        try:
            d = fetch_okx_funding(sym)
            if d.get("code") == "0" and d.get("data"):
                okx[sym] = float(d["data"][0]["fundingRate"])
        except Exception:
            pass
    prem_map = {x["symbol"]: x for x in prem}
    adl_map = {x["symbol"]: x.get("adlRisk") for x in adl}
    by_map = {
        x["symbol"]: float(x["fundingRate"])
        for x in bybit.get("result", {}).get("list", [])
        if x.get("fundingRate")
    }
    rows = []
    for sym in C.SYMBOLS:
        p = prem_map.get(sym)
        if p:
            con.execute(
                "INSERT INTO premium_index VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    sym,
                    now_ms,
                    float(p["markPrice"]),
                    float(p["indexPrice"]),
                    float(p["lastFundingRate"]),
                    int(p.get("nextFundingTime") or 0),
                ),
            )
            rows.append(
                {
                    "symbol": sym,
                    "mark": float(p["markPrice"]),
                    "basis_pct": (float(p["markPrice"]) - float(p["indexPrice"]))
                    / float(p["indexPrice"])
                    * 100,
                    "funding_pct8": float(p["lastFundingRate"]) * 100,
                    "adl": adl_map.get(sym),
                    "okx": okx.get(sym),
                    "bybit": by_map.get(sym),
                }
            )
    snap = {"utc": dt.datetime.now(dt.timezone.utc).isoformat(), "rows": rows}
    if own:
        con.close()
    return snap


def backfill_funding(symbols=None, start="2026-01-01", con=None):
    """2026 basindan bugune funding + 8s mumleri sayfalanarak ceker."""
    own = con is None
    con = con or S.connect()
    st = int(
        dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp()
        * 1000
    )
    end = int(time.time() * 1000)
    counts = {}
    for sym in symbols or C.SYMBOLS:
        nf = nk = 0
        cur = st
        while cur < end:
            batch = fetch_funding(sym, 1000, cur, end)
            if not batch:
                break
            for x in batch:
                if x.get("rateType") == "Regular":
                    con.execute(
                        "INSERT INTO funding VALUES (?,?,?,NULL,NULL,'Regular') ON CONFLICT DO NOTHING",
                        (sym, int(x["fundingTime"]), float(x["fundingRate"])),
                    )
                    nf += 1
            cur = int(batch[-1]["fundingTime"]) + 1
            if len(batch) < 1000:
                break
        cur = st
        while cur < end:
            batch = fetch_klines(sym, "8h", 1000, cur, end)
            if not batch:
                break
            for k in batch:
                con.execute(
                    "INSERT INTO candles VALUES (?,'8h',?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                    (
                        sym,
                        int(k[0]),
                        float(k[1]),
                        float(k[2]),
                        float(k[3]),
                        float(k[4]),
                        float(k[5]),
                    ),
                )
                nk += 1
            cur = int(batch[-1][0]) + 1
            if len(batch) < 1000:
                break
        counts[sym] = {"funding": nf, "candles_8h": nk}
    if own:
        con.close()
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", action="store_true")
    ap.add_argument("--backfill-funding", action="store_true")
    a = ap.parse_args()
    if a.snapshot:
        s = snapshot()
        print(
            json.dumps(
                {"utc": s["utc"], "n": len(s["rows"]), "btc": s["rows"][0]},
                ensure_ascii=False,
                indent=2,
            )
        )
    if a.backfill_funding:
        print(json.dumps(backfill_funding(), indent=2))


if __name__ == "__main__":
    main()
