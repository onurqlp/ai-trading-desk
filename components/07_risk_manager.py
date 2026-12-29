"""Bilesen 07 — AI'dan bagimsiz, sabit risk sinirlari.

Kullanim:
    python -m desk.components.07_risk_manager --self-test

Bu modulde hicbir 'set_limit' / 'update_limit' fonksiyonu yoktur.
risk_limits.json degistirilirse verify_risk_config() False dondurur ve tum
emirler reddedilir (fail-closed).
"""

import argparse
import json

from .. import config as C


def check(order_notional, exposure, daily_pnl, data_age_sec=0, price_ok=True):
    L = C.RISK_LIMITS
    if not C.verify_risk_config():
        return False, "risk config hash uyuşmazlığı (fail-closed)"
    if not L["paper_only"] or L["allow_private_api"]:
        return False, "paper-only kuralı ihlali"
    if order_notional <= 0 or not math_isfinite(order_notional):
        return False, "geçersiz emir büyüklüğü"
    if daily_pnl <= L["daily_loss_limit"]:
        return False, f"günlük zarar limiti: {daily_pnl} <= {L['daily_loss_limit']}"
    if order_notional > L["max_order_notional"]:
        return False, f"emir üst sınırı: {order_notional} > {L['max_order_notional']}"
    if exposure + order_notional > L["max_exposure"]:
        return (
            False,
            f"toplam maruziyet sınırı: {exposure + order_notional} > {L['max_exposure']}",
        )
    if data_age_sec > L["max_data_age_sec"]:
        return False, f"veri bayat: {data_age_sec}s > {L['max_data_age_sec']}s"
    if not price_ok:
        return False, "fiyat doğrulaması başarısız"
    return True, "OK"


def math_isfinite(x):
    import math

    return math.isfinite(x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        cases = [
            (check(100, 0, 0), True),
            (check(501, 0, 0), False),
            (check(100, 2950, 0), False),
            (check(100, 0, -200), False),
            (check(100, 0, 0, data_age_sec=999), False),
            (check(100, 0, 0, price_ok=False), False),
        ]
        for res, expected in cases:
            assert res[0] is expected, (res, expected)
        print("RISK_SELF_TEST_PASS", json.dumps({"sha256": C.risk_config_sha256()}))


if __name__ == "__main__":
    main()
