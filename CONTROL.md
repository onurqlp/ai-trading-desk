# CONTROL.md — Adım Adım Kontrol Listesi (PASS / FAIL)

Her adım yalnızca kanıtla PASS olur. Kanıt: komut çıktısı, test sonucu veya dosya içeriği.
Bir adım FAIL ise sonraki adıma geçilmez; hata giderilip tekrar çalıştırılır.

| Adım | İş | Komut / Yöntem | PASS kriteri | Durum |
|---|---|---|---|---|
| 0 | Ortam | `python -m venv desk/.venv`; pip install | `pytest -q` hatasız, tüm modüller import edilebilir | ⬜ |
| 1 | Açık API + CORS | Binance/OKX/Bybit public uçlarına Vercel `Origin` ile istek | 6 uç HTTP 200 + CORS izinli; anahtar gerekmez | ⬜ |
| 2 | Veri deposu | `python -m desk.storage --backfill` | DuckDB: 524 × 8s mum, 8 parite funding; mevcut CSV ile birebir eşleşme | ⬜ |
| 3 | **Canlı site (İLK TESLİM)** | `desk/live/panel.html` + Vercel deploy + GitHub | Yayındaki URL HTTP 200, veri dolu, konsol hatası 0, 30 sn'de otomatik yenilenir | ⬜ |
| 4 | GitHub deposu | `git init/add/commit/push`, `.gitignore` | Kaynak yüklü; token, `.venv`, `*.db`, `state/` depoda yok | ⬜ |
| 5 | Anomali + Backtest + Doğrulama | `pytest -q desk/tests` + regresyon çalıştırması | Komisyon/kayma/look-ahead/up-to-date kontrolleri PASS; 2026 mevcut ölçümleriyle uyum; out-of-sample + çoklu-test kapısı PASS | ⬜ |
| 6 | Risk + Paper motor | `pytest -q desk/tests/test_paper_risk.py` + statik tarama | Private API / gerçek emir çağrısı **0**; risk limitleri AI tarafından değiştirilemez | ⬜ |
| 7 | Zamanlayıcı + günlük rapor | `python -m desk.scheduler --once` | Her bileşen sırayla çalışır, `reports/` ve `state/heartbeat.json` güncellenir | ⬜ |
| 8 | **EN SON: Telegram** | `python -m desk.components.09_telegram --dry-run` | Dry-run önizleme üretir; canlı gönderim yalnızca env + açık onayla; emir komutu yok | ⬜ |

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
| `09_telegram` | Dry-run; token olmadan ağ çağrısı yapmaz |
| `10_daily_report` | Sayılar `experiments`/`anomalies` tablolarından gelir; toplam tutarlılık testi |
| `live/` | Tarayıcı 30 sn'de yeniler; veri dolu; konsol hatası 0 |

## Güvenlik kuralı (tüm adımlar)
Gerçek emir yok · fonlu hesap anahtarı yok · private endpoint çağrısı yok ·
risk limitleri sabit ve AI'dan bağımsız · sırlar yalnızca env.
