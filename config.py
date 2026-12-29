"""Ortak yapilandirma: yollar, semboller, maliyet varsayimlari, sabit risk limitleri.

SIR TOPLANMAZ: bu modulde anahtar/token bulunmaz. Tum gizli degerler env'den okunur.
"""

import hashlib
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
PARENT = BASE.parent
DATA = BASE / "data"
STATE = BASE / "state"
REPORTS = BASE / "reports"
LIVE = BASE / "live"
DB = DATA / "desk.duckdb"
RISK_CONFIG = BASE / "risk_limits.json"

for d in (DATA, STATE, REPORTS):
    d.mkdir(parents=True, exist_ok=True)

SYMBOLS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "LINKUSDT",
]
ADL_CORE = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "ADAUSDT", "LINKUSDT"]
LEVERAGES = (30, 40, 50)
MMR = 0.004  # BTCUSDT en kucuk kademe surdurme teminati
TAKER = 0.0005  # USD-M Futures takerkomisyonu
MAKER = 0.0002
ROUND_TRIP_COST = 0.0015  # spread basabasihesabi icin tur maliyeti
SLIPPAGE = 0.0005

FAPI = "https://fapi.binance.com/fapi/v1/"
OKX = "https://www.okx.com/api/v5/public/"
BYBIT = "https://api.bybit.com/v5/market/"

# Paper trading icin sabit, sigorta edilmis risk sinirlari (AI degistiremez).
RISK_LIMITS = {
    "max_order_notional": 500.0,
    "max_exposure": 3000.0,
    "daily_loss_limit": -200.0,
    "max_data_age_sec": 600,
    "paper_only": True,
    "allow_private_api": False,
}


def risk_config_sha256() -> str:
    """risk_limits.json icerik hash'i; calisma zamaninda sabit karsilastirma icin."""
    if not RISK_CONFIG.exists():
        RISK_CONFIG.write_text(
            json.dumps(RISK_LIMITS, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return hashlib.sha256(RISK_CONFIG.read_bytes()).hexdigest()


def verify_risk_config() -> bool:
    try:
        return json.loads(RISK_CONFIG.read_text(encoding="utf-8")) == RISK_LIMITS
    except Exception:
        return False
