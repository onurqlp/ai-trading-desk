# AI Trading Desk (paper-only)

Gerçek Binance / OKX / Bybit **açık** verisiyle çalışan 9 modüllü kripto araştırma masası.
**Gerçek emir yok · fonlu hesap anahtarı yok · private API çağrısı yok · yatırım tavsiyesi değildir.**

- Canlı site: https://ai-trading-desk-onurqlp-7179.vercel.app/
- GitHub: https://github.com/onurqlp/ai-trading-desk
- Hedef ve kurallar: `goal.md` · Adım adım kontrol: `CONTROL.md`

## Kurulum
```powershell
python -m venv desk/.venv
desk/.venv/Scripts/python.exe -m pip install -r desk/requirements.txt
```

## Çalıştırma
```powershell
# Tek tam tur (canlı veri + anomali + günlük rapor + kalp atışı)
desk/.venv/Scripts/python.exe -m desk.scheduler --once

# Sürekli (bilgisayar uykuda olmamalı; TR saati)
desk/.venv/Scripts/python.exe -m desk.scheduler --loop

# Yerel canlı panel (http://127.0.0.1:8765/)
desk/.venv/Scripts/python.exe -m desk.live.server --port 8765

# 2026 regresyon ve araştırma hattı (eksiksiz 1086 bar, hash-sabitli)
desk/.venv/Scripts/python.exe -m desk.components.05_backtester --regression
desk/.venv/Scripts/python.exe -m desk.storage --backfill-complete
desk/.venv/Scripts/python.exe -m desk.pipeline --research
desk/.venv/Scripts/python.exe -m pytest -q desk/tests
```

## Bileşenler ve doğrulama
| Modül | Görev | Doğrulama |
|---|---|---|
| `components/01_market_data.py` | Açık OHLCV / funding / premium / ADL / OKX / Bybit | `--snapshot` → 8 parite; anahtarsız |
| `components/02_anomaly_scanner.py` | Funding, hacim z, baz, 50x fitil eşikleri | `--scan`; sentetik hacim testi |
| `components/03_news_sentiment.py` | Açık haber/RSS + sözlük skoru | `--once` (env gerekmez) |
| `components/04_hypothesis_gen.py` | Makine okunabilir hipotez spec | `--generate`; seed + prompt_version kaydı |
| `components/05_backtester.py` | Look-ahead'siz olay çalışması + walk-forward | `--regression` → 5/5 PASS (524 mum, %39,12, %1,49, %93,7) |
| `components/06_validator.py` | OOS, 2x maliyet, Bonferroni, parametre | `--self-test` → aşırı uyan stratejiyi REJECT |
| `components/07_risk_manager.py` | Sabit, hash doğrulamalı limitler | `--self-test` → 6/6 PASS, fail-closed |
| `components/08_paper_trader.py` | Sinyal → risk → simüle fill → kayıt | `--demo`; private API AST testi |
| `components/09_telegram.py` | **EN SON**: opt-in, salt okunur bildirim | `--dry-run`; token yalnızca env |
| `components/10_daily_report.py` | Günlük markdown + `live/state.json` | `--build` |
| `auto_deploy.py` | `live/state.json` değişince otomatik GitHub commit/push → Vercel auto-deploy | `--once` / `scheduler --once`: `deployed` veya `unchanged` |
| `live/` | 30 sn otomatik yenilenen canlı panel | Tarayıcı: veri dolu, konsol hatası 0 |

> **Telegram:** kullanıcı kararıyla projeden tamamen kaldırıldı (bildirim/gönderim yok).
> **7/24 otomasyon:** PC uykuda olmadığı için `python -m desk.scheduler --loop` sürekli çalışır;
> her 15 dk'da veri/anomali/state senkronu, 02:00 gece hazırlığı, 07:00 günlük rapor.
| `pipeline.py` | Hipotez → backtest → doğrulama → `experiments` | `--research` |

## Sahte kasa ($100, paper-only)
`paper_wallet.py` gerçek açık markPrice ile değerlenen $100'luk simülasyon kasasıdır:
```powershell
desk/.venv/Scripts/python.exe -m desk.paper_wallet --init
desk/.venv/Scripts/python.exe -m desk.paper_wallet --status
desk/.venv/Scripts/python.exe -m desk.paper_wallet --buy BTCUSDT 0.0003
desk/.venv/Scripts/python.exe -m desk.paper_wallet --sell BTCUSDT 0.0003
```
Canlı HUD sağ üstteki büyük rakam **kasa varlığı** (`$100,00`), alt satırda başlangıç/PnL ve canlı BTC mark gösterilir. Alım/satım `07_risk_manager` + nakit yeterliliğinden geçer; komisyon %0,05 düşülür; gerçek emir/anahtar yok.

**Otomatik paper strateji** (`paper_strategy.py`, `scheduler --loop` içinde her 5 dk):
gerçek 1 dk BTCUSDT EMA8/EMA21 yönü, long-only, **kaldıraç yok**, işlem başına ≤%10 kasa,
nakit + risk kapısı; ilk işlem `23:04 TR BUY 0,00020675 BTC @ $48.367,49 = $10 nominal, fee $0,005`.
Kâr/zarar gerçek fiyattan dürürüst kaydedilir; komisyon nedeniyle kenarsız strateji kasa erir.

## Veri ve güvenlik
- DuckDB: `data/desk.duckdb` (`candles`, `funding`, `premium_index`, `anomalies`, `hypotheses`, `experiments`, `paper_orders`, `reports`, `state`).
- `risk_limits.json` değiştirilirse tüm emirler **fail-closed** reddedilir; risk limitlerini değiştiren API yoktur.
- Sırlar depoya yazılmaz; `.gitignore` `.venv/`, `*.db`, `state/`, `reports/`, `.env*` dosyalarını hariç tutar.
