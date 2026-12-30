# CONTROL.md — Adım Adım Kontrol Listesi (PASS / FAIL)

Her adım yalnızca kanıtla PASS olur. Kanıt: komut çıktısı, test sonucu veya dosya içeriği.
Bir adım FAIL ise sonraki adıma geçilmez; hata giderilip tekrar çalıştırılır.

| Adım | İş | Komut / Yöntem | PASS kriteri | Durum |
|---|---|---|---|---|
| 0 | Ortam | `python -m venv desk/.venv`; pip install | `pytest -q` hatasız, tüm modüller import edilebilir | ✅ PASS |
| 1 | Açık API + CORS | Binance/OKX/Bybit public uçlarına Vercel `Origin` ile istek | 6 uç HTTP 200 + CORS izinli; anahtar gerekmez | ✅ PASS |
| 2 | Veri deposu | `python -m desk.storage --backfill` | DuckDB: 524 × 8s mum, 8 parite funding; mevcut CSV ile birebir eşleşme | ✅ PASS |
| 3 | **Canlı site (İLK TESLİM)** | `desk/live/index.html` + Vercel deploy + GitHub | Yayındaki URL HTTP 200, veri dolu, konsol hatası 0, 30 sn'de otomatik yenilenir | ✅ PASS |
| 4 | GitHub deposu | `git init/add/commit/push`, `.gitignore` | Kaynak yüklü; token, `.venv`, `*.db`, `state/` depoda yok | ✅ PASS |
| 5 | Anomali + Backtest + Doğrulama | `pytest -q desk/tests` + regresyon çalıştırması | Komisyon/kayma/look-ahead/up-to-date kontrolleri PASS; 2026 mevcut ölçümleriyle uyum; out-of-sample + çoklu-test kapısı PASS | ✅ PASS |
| 6 | Risk + Paper motor | `pytest -q desk/tests/test_paper_risk.py` + statik tarama | Private API / gerçek emir çağrısı **0**; risk limitleri AI tarafından değiştirilemez | ✅ PASS |
| 7 | Zamanlayıcı + günlük rapor | `python -m desk.scheduler --once` | Her bileşen sırayla çalışır, `reports/` ve `state/heartbeat.json` güncellenir | ✅ PASS |
| 8 | Telegram | **KALDIRILDI** (kullanıcı kararı) | `09_telegram.py` ve tüm gönderim kodu silindi; yerine `auto_deploy.py` otomatik state senkronu eklendi | ✅ N/A |

## Bileşen → Doğrulama

| Bileşen | Nasıl doğrulanır |
|---|---|
| `01_market_data` | Public uçlar anahtarsız; 8s mum sayısı ve funding zaman hizası testle doğrulanır |
| `02_anomaly_scanner` | Sentetik funding/hacim ekstremi ile eşik aşımı ve cooldown testi |
| `03_news_sentiment` | Fixture metinlerle skor + kaynak URL/zaman damgası; ağ kapalıyken graceful degrade |
| `04_hypothesis_gen` | Şablon spec şeması + prompt/seed kaydı; rastgele sonuç uydurma yok |
| `05_backtester` | Bilinen 2026 olayları + maliyet/look-ahead/çakışan sinyal birim testleri |
| `06_validator` | Sızıntılı strateji örneği reddedilir; çoklu-test düzeltmesi uygulanır |
| `07_risk_manager` | Limit aşımı testleri; config hash doğrulaması |
| `08_paper_trader` | Sinyal→risk→simülasyon→log akışı; bakiye ve pozisyon mutasyonu testi |
| `auto_deploy` | `live/state.json` değişince yalnız o dosyayı commit/push; `deployed`/`unchanged` |
| `10_daily_report` | Sayılar `experiments`/`anomalies` tablolarından gelir; toplam tutarlılık testi |
| `live/` | Tarayıcı 30 sn'de yeniler; veri dolu; konsol hatası 0 |

## Güvenlik kuralı (tüm adımlar)
Gerçek emir yok · fonlu hesap anahtarı yok · private endpoint çağrısı yok ·
risk limitleri sabit ve AI'dan bağımsız · sırlar yalnızca env.

## Doğrulama kanıtları
- **Adım 0:** `VENV_OK 4.6.0 3.1.2 2.0.1`; `10 passed in 1.09s`
- **Adım 1:** Binance klines/funding/premiumIndex/ADL `CORS=*`, OKX/Bybit `CORS=https://example.vercel.app`, 6/6 HTTP 200
- **Adım 2:** `BACKFILL_OK rows=524`; `candles=524`, `funding=524`
- **Adım 3 (Gate 1 · altın-siyah dot HUD):** `https://ai-trading-desk-onurqlp-7179.vercel.app/` → HTTP 200, commit `5b4f181`, tarayıcı ekran görüntüsü: çift dönen altın radar + merkez altıgen ✓ + dot/nokta vurguları + BTC/ETH gerçek 8s mum grafikleri + laboratuvar şeridi + token/funding/paper-log üçlüsü; `console: []` (0 hata), sayaç 30→22→24 sn ve BTC mark 47.935,3 → 47.945,2 (otomatik yenileme doğrulandı); `paper_log`: `21:57 BTCUSDT BUY 96$`.
- **Gate 2 hazır:** `desk/dot_ic_qc.md` — Dot'un 6 Astra 6.2 alt ajanı için çapraz QC listesi, komutları, rapor şablonu ve devir promptu (henüz çalıştırılmadı).
- **Adım 4:** `https://github.com/onurqlp/ai-trading-desk`, commit `7f98780` + `13e5e23`; `.gitignore` ile `.venv/`, `*.db`, `state/`, `reports/`, `.env*` hariç
- **Adım 5:** `REGRESSION_PASS` 5/5 (524; 1,32%; 39,12%; 1,49%; 93,7%); `desk.pipeline --research` → 5 hipotez, **5 REJECT** (maliyet + OOS + çoklu-test kapası çalışıyor)
- **Adım 6:** `RISK_SELF_TEST_PASS`; AST taramasında private alan/emir ucu **0**; paper demo `FILLED_PAPER`, 48.000 notional `REJECTED`
- **Adım 7:** `scheduler --once` → `market_data: OK`, `anomaly_scanner: OK`, `daily_report: OK`; `state/heartbeat.json`, `reports/daily_*.md`, `live/state.json` güncellendi
- **Adım 8:** Telegram kullanıcı kararıyla projeden tamamen kaldırıldı (`09_telegram.py` ve preview silindi). Yerine `auto_deploy.py` eklendi: `live/state.json` değiştiğinde yalnız o dosya GitHub'a commit/push edilir → Vercel auto-deploy. 03/04 tamamlandı: canlı RSS/Binance duyuru (`20 haber`, 3 kaynak, `mean_score=-0,1`), 5 deterministik hipotez (`prompt_version=desk-hyp-v1`, `seed=2026`).
- **Tüm CONTROL.md adımları PASS (0–8).**

## Gate 2–6 kapanış (29 Ara 2026 22:40 TR)
- **Gate 2:** `gate2_dot_ic_qc_sonuc.md` — Dot 6 Astra 6.2 alt ajanı; ilk canlı 6/6 FAIL → yerel aday (`0495086a…`) 6/6 PASS + 22:24 ayrı GO ile A3/A4 çekirdek düzeltmeleri.
- **Gate 3:** `qc_12_alt_ajan.md` — 12 bağımsız salt-okunur alt ajan QC: 10 doğrudan PASS, 2 (QC4/QC12) `03ec23d` ile çözüldü, **0 bloke FAIL**, 1 bilinen görsel sadakat HOLD (QC1).
- **Gate 4:** Dot REZERVE (`session.prompt`, `delivered: true`); yeni üretim/yayın yok.
- **Gate 5:** Son kontrol — `GIT_STATUS=0`, `161 passed`, `REGRESSION_PASS`, `RISK_SELF_TEST_PASS`, canlı HTTP 200 + SHA `0495086a…`, Vercel READY.
- **Gate 6:** Teslim — canlı URL, GitHub, 12'li QC tablosu, kanıtlar ve bilinen sınırlar.
- **Son kullanıcı kararları (29 Ara 22:40+):** Telegram tamamen kaldırıldı; PC uyumayacağı için `scheduler --loop` sürekli çalışıyor; 5. sınır çözüldü (`auto_deploy.py` ile `live/state.json` → GitHub/Vercel otomatik senkron).
- **Gate 6 Delta QC (22:40–22:52):** Telegram tamamen kaldırıldı · `auto_deploy.py` otomatik state senkronu (`DEPLOYED f1b84ef`) · `scheduler --loop` 7/24 çalışıyor · Mithat'ın "grafik oynamıyor" geri bildirimi `dc2dc4d` ile giderildi (2 sn canlı fiyat tik'i + son mum/SVG güncellemesi + tarama çizgisi; canlıda `$47.765,0 → $47.760,1`, 0 konsol hatası).
- **Canlı grafik aralığı (`264af3d`):** 8s → **gerçek 1 dk mum** + 2 sn canlı tik (Binance 30s desteklemiyor, HTTP 400); araştırma/risk motoru 8s kalır.
- **Araştırma verisi aktivasyonu (Onuralp GO, 23:20 TR):** Dot'un 6/6 doğruladığı eksiksiz kaynak `data/RESEARCH_BTCUSDT_2026_8H_COMPLETE.csv` (1.086 × 8s, SHA `11b3b1de…`) `config.py` içinde hash-sabitli etkinleştirildi; `pipeline.py` yalnız bu sabit kaynağı kabul eder, ad-hoc `source_path` hâlâ reddedilir, hash değişirse fail-closed. DuckDB'ye append-only yüklendi (`candles=1086`, `funding=1086`). `desk.pipeline --research`: **5/5 REJECT** (maliyet + OOS + Bonferroni kapası; uydurma kâr yok), `REGRESSION_PASS` 5/5 ve `161 passed` korundu. `state.json`: `experiments=10, accepted=0, rejected=10, anomalies=2`, otomatik deploy edildi.
- **Sahte kasa (`9f6508c`, 30 Ara 22:35 TR):** `paper_wallet.py` `$100` ile başlatıldı (`PAPER-USD-100`, nakit $100, 0 işlem, gerçek açık markPrice ile MTM, komisyon %0,05, `07_risk_manager` + nakit kuralı). Canlı HUD sağ üst rakam = **kasa varlığı `$100,00`**, alt satır `başlangıç $100 · PnL +$0,00 (0,00%) · BTC $48.245,2`; `node --check` 0, konsol hatası 0, `pytest` **165 passed**.
- **Kaldıraçsız otomatik paper strateji (`a410460`, 23:04 TR):** `paper_strategy.py` gerçek 1 dk EMA8/EMA21 ile 5 dk'da bir çalışır (`scheduler --loop` yeniden başlatıldı, PID 23720/21916); long-only, ≤%10 kasa/işlem, kaldıraç yok, komisyon %0,05, risk+nakit kapısı. İlk işlem `BUY 0,00020675 BTC @ $48.367,49` ($10, fee $0,005); kasa `cash=$89,995 + pozisyon`, equity ≈ $100,00. `pytest` **168 passed**, `node --check` 0, 0 konsol hatası, Vercel READY. Risk limitleri (`f756c15f…`) değişmedi.
- **Kalan bilinen sınırlar:** (1) eksiksiz veriyle bile 5 hipotez maliyet/OOS/çoklu-test kapısından geçemedi (kârlı strateji **0**; gerçek emir/para yatırma yok); (2) HUD video ile piksel-birebir değil (sağ radar 6 düğüm, mobil KPI 3 sütun); hareket artık canlı.
