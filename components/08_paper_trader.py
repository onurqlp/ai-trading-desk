"""Bilesen 08 — Paper trading simulasyonu (gerçek emir YOK).

Akis: Sinyal -> 07_risk_manager kontrolu -> simule fill -> paper_orders kaydi.
Bu modulde apiKey, secret, create_order veya herhangi bir private endpoint yoktur.

Kullanim:
    python -m desk.components.08_paper_trader --demo
"""

import argparse
import json
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import time
import uuid
import duckdb

from .. import config as C
from .. import storage as S

# DuckDB dosyasi tek yazici proses kısıtına sahiptir. Bu kilit aynı prosesin
# tüm submit çağrılarını serileştirir; harici DB yazıcılarını kapsamaz.
_SUBMIT_LOCK = threading.RLock()


def _risk():
    import importlib

    return importlib.import_module("desk.components.07_risk_manager")


def _exposure_and_pnl(con, now_ms):
    # Is gunu Europe/Istanbul gecesinden ertesi geceye; elde yalniz kayit
    # ts_ms var, ayrica gerceklesen PnL zamani yok. Acik/kapali pozisyon
    # netleme modellenmedigi icin maruziyet tum FILLED_PAPER kayitlaridir.
    try:
        tr_now = datetime.fromtimestamp(now_ms / 1000, ZoneInfo("Europe/Istanbul"))
        start = tr_now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        start_ms, end_ms = int(start.timestamp()*1000), int(end.timestamp()*1000)
    except (OSError, OverflowError, ValueError, ZoneInfoNotFoundError):
        return None, None
    rows = con.execute(
        "SELECT qty, price, pnl, ts_ms, symbol, side, status FROM paper_orders"
    ).fetchall()
    finite = _risk().math_isfinite
    exposure, daily_pnl = 0, 0
    for qty, price, pnl, ts_ms, symbol, side, status in rows:
        if (not finite(qty) or qty <= 0 or not finite(price) or price <= 0
                or not finite(pnl) or type(ts_ms) is not int or ts_ms <= 0
                or ts_ms > now_ms or symbol not in C.SYMBOLS
                or side not in ("BUY", "SELL") or status != "FILLED_PAPER"):
            return None, None
        value = qty * price
        if not finite(value) or value <= 0:
            return None, None
        exposure += value
        if start_ms <= ts_ms < end_ms:
            daily_pnl += pnl
    return exposure, daily_pnl


def _is_autocommit(con):
    # DuckDB: iki ayrik SELECT autocommit ise farkli transaction ID,
    # zaten acik islemde ayni ID verir. Ic ice BEGIN denemesi ise cagiranin
    # islemini abort edebildiginden once yazmasiz tespit zorunlu.
    try:
        a = con.execute("SELECT current_transaction_id()").fetchone()[0]
        b = con.execute("SELECT current_transaction_id()").fetchone()[0]
        return type(a) is int and type(b) is int and a != b
    except Exception:
        return False


def submit(symbol, side, qty, price, con=None, note="paper simulation", *,
           source_ts_ms=None):
    """Simule emir; kaynak UTC epoch milisaniye damgasi zorunludur.

    Cagiran katman damgayi acik piyasa kaynagina baglamakla sorumludur;
    bu fonksiyon damganin turunu, gelecekte olmamasini ve tazeligini kontrol eder.
    Gecersiz girdi risk kapisindan once DB baglantisi acmaz.
    Disaridan gelen con autocommit olmali; aktif caller islemine dokunulmaz.
    Cagiran, submit boyunca con'u baska kodun eszamanli kullanmamasini saglar.
    """
    def rejected(reason, notional=None):
        return {"status": "REJECTED", "reason": reason, "notional": notional}

    risk = _risk()
    if type(symbol) is not str or symbol not in C.SYMBOLS:
        return rejected("geçersiz sembol")
    if type(side) is not str or side not in ("BUY", "SELL"):
        return rejected("geçersiz yön")
    if not risk.math_isfinite(qty) or qty <= 0:
        return rejected("geçersiz miktar")
    if not risk.math_isfinite(price) or price <= 0:
        return rejected("geçersiz fiyat")
    notional = qty * price
    if not risk.math_isfinite(notional) or notional <= 0:
        return rejected("geçersiz emir büyüklüğü")
    if type(source_ts_ms) is not int or source_ts_ms <= 0:
        return rejected("güvenilir kaynak zamanı zorunlu", notional)

    def data_age():
        elapsed_ms = int(time.time() * 1000) - source_ts_ms
        return elapsed_ms / 1000 if elapsed_ms >= 0 else None

    ok, reason = risk.check(notional, 0, 0, data_age_sec=data_age(), price_ok=True)
    if not ok:
        return rejected(reason, notional)

    with _SUBMIT_LOCK:
        # Kilit beklerken fiyat bayatlamis veya risk dosyasi degismis olabilir.
        ok, reason = risk.check(notional, 0, 0, data_age_sec=data_age(), price_ok=True)
        if not ok:
            return rejected(reason, notional)
        own = con is None
        if own:
            try:
                con = S.connect()
            except duckdb.Error:
                return rejected("paper DB bağlantısı doğrulanamadı", notional)
        begun = False
        try:
            if not _is_autocommit(con):
                return rejected("caller işlemi aktif veya bağlantı durumu bilinmiyor", notional)
            con.execute("BEGIN TRANSACTION")
            begun = True
            now_ms = int(time.time() * 1000)
            exposure, daily_pnl = _exposure_and_pnl(con, now_ms)
            ok, reason = risk.check(notional, exposure, daily_pnl,
                                    data_age_sec=data_age(), price_ok=True)
            if not ok:
                return rejected(reason, notional)
            fee = notional * C.TAKER
            oid = "PAPER-" + uuid.uuid4().hex[:10]
            con.execute(
                "INSERT INTO paper_orders VALUES (?,?,?,?,?,?,?,?,?,?)",
                (oid, now_ms, symbol, side, qty, price, fee, "FILLED_PAPER", 0.0, note),
            )
            con.execute("COMMIT")
            begun = False
            return {
                "id": oid,
                "status": "FILLED_PAPER",
                "notional": notional,
                "fee": fee,
                "reason": reason,
            }
        except duckdb.Error:
            return rejected("paper DB işlemi doğrulanamadı", notional)
        finally:
            # Yalniz submit'in basariyla baslattigi islemi geri al.
            if begun:
                try:
                    con.execute("ROLLBACK")
                except duckdb.Error:
                    pass
            if own:
                con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true",
                    help="yalnız bellek içinde sentetik paper simülasyonu")
    a = ap.parse_args()
    if a.demo:
        con = duckdb.connect(":memory:")
        try:
            con.execute(S.SCHEMA)
            result = submit("BTCUSDT", "BUY", 0.002, 48000.0, con=con,
                            note="synthetic in-memory demo",
                            source_ts_ms=int(time.time() * 1000))
            print(json.dumps(result, indent=2))
        finally:
            con.close()


if __name__ == "__main__":
    main()
