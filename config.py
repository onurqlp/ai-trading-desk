"""Ortak yapilandirma: yollar, semboller, maliyet varsayimlari, sabit risk limitleri.

SIR TOPLANMAZ: bu modulde anahtar/token bulunmaz. Tum gizli degerler env'den okunur.
"""

import hashlib
import json
from pathlib import Path
from types import MappingProxyType

BASE = Path(__file__).resolve().parent
PARENT = BASE.parent
DATA = BASE / "data"
STATE = BASE / "state"
REPORTS = BASE / "reports"
LIVE = BASE / "live"
DB = DATA / "desk.duckdb"
RISK_CONFIG = BASE / "risk_limits.json"

# Onuralp GO (29 Ara 2026): Dot'un 6/6 dogruladigi eksiksiz 2026 8s kaynak.
# Hash sabitlenmistir; dosya degisirse arastirma fail-closed bloklanir.
RESEARCH_CSV = DATA / "RESEARCH_BTCUSDT_2026_8H_COMPLETE.csv"
RESEARCH_CSV_SHA256 = "11b3b1de461668c32f61fc21173de97017141e70c855e840d6469a1dcdf0c243"
ACTIVE_RESEARCH_SOURCE = True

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
_PINNED_RISK_LIMITS = MappingProxyType(
    {
        "max_order_notional": 500.0,
        "max_exposure": 3000.0,
        "daily_loss_limit": -200.0,
        "max_data_age_sec": 600,
        "paper_only": True,
        "allow_private_api": False,
    }
)
# Bu sabit mevcut onayli risk dosyasinin ham bayt hash'idir.
RISK_CONFIG_SHA256 = "f756c15f5aedec81435f7b77da86b574cb25cdc3d4f9e94bc6173d2dbb56d747"
RISK_LIMITS = _PINNED_RISK_LIMITS


def risk_config_sha256() -> str | None:
    """Yalnizca mevcut dosyayi oku; eksik dosyayi asla olusturma."""
    try:
        return hashlib.sha256(RISK_CONFIG.read_bytes()).hexdigest()
    except OSError:
        return None


def verify_risk_config() -> bool:
    try:
        raw = RISK_CONFIG.read_bytes()
        if hashlib.sha256(raw).hexdigest() != RISK_CONFIG_SHA256:
            return False
        if RISK_LIMITS is not _PINNED_RISK_LIMITS:
            return False
        parsed = json.loads(raw.decode("utf-8"))
        return (
            type(parsed) is dict
            and parsed.keys() == RISK_LIMITS.keys()
            and all(
                type(parsed[k]) is type(v) and parsed[k] == v
                for k, v in RISK_LIMITS.items()
            )
        )
    except Exception:
        return False
