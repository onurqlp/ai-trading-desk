# Gate 2 — Dot İç 6 Alt Ajan Çapraz QC (HAZIR · çalıştırılacak)

Durum: **Hazırlandı, henüz çalıştırılmadı.** Gate 1 (`desk/live/index.html` altın-siyah HUD
+ `panel.html` + `live/state.json` + `paper_log`) tamamlandı ve yayına alındı.
Bu dosya, Dot oturumundaki **6 Astra 6.2 alt ajanına** verilecek çapraz QC görevidir.
Her alt ajan yalnızca **okunur**; kendi bulgusunu `PASS / FAIL / HOLD` + kanıtla yazar.
**Herhangi bir FAIL Gate 3'e geçişi bloke eder.**

## Ortak kilit kurallar
Gerçek emir yok · fonlu hesap anahtarı yok · private API yok · sahte bakiye/kâr yok ·
risk limitleri bağımsız · sırlar yalnızca env · canlı veri gerçek Binance/OKX/Bybit açık API + DuckDB.

## 6 alt ajan ve kontrol listesi

| # | Alt ajan (Astra 6.2) | Kontrol | PASS kriteri / kanıt |
|---|---|---|---|
| 1 | **Görsel sadakat** | Video kareleri vs `live/index.html`: çift altın radar, merkez altıgen + akan ışık, nokta/dot vurguları, KPI şeridi, 2 mum grafiği, laboratuvar şeridi, alt üçlü panel | 6/6 blok görsel olarak örtüşür; ekran görüntüsü |
| 2 | **Canlı veri & CORS** | 6 uç (Binance klines/funding/premiumIndex/ADL + OKX + Bybit), 30 sn `setInterval`, 12 sn abort, önbellek | 6/6 HTTP 200 + CORS; tarayıcıda gerçek sayılar |
| 3 | **Finansal bütünlük** | Sahte bakiye/$80→$62k metni taraması; `REGRESSION_PASS` 5/5; maliyet/look-ahead | sahte kâr **0**; `05_backtester --regression` 5/5 |
| 4 | **Güvenlik** | AST ile `apiKey`/`create_order`/private uç; `.gitignore`; `risk_limits.json` hash | ihlal **0**; `pytest -q desk/tests` 10/10 |
| 5 | **Mobil & çalışma zamanı** | 360/390/768/1280 px; tarayıcı konsol; yatay taşma | konsol hatası **0**, taşma **0**, veri dolu |
| 6 | **Durum tutarlılığı & doküman** | DuckDB ↔ `live/state.json` ↔ panel (`5 / 0 / 5`, paper_log); `goal.md` ≤4.000; `CONTROL.md` 0–8 | sayılar birebir; `CONTROL.md` güncel |

## Çalıştırma komutları (her alt ajan kendi kanıtını üretir)
```powershell
$py='C:\Users\Pc\Documents\Varsayılan Proje\desk\.venv\Scripts\python.exe'
& $py -m pytest -q desk/tests
& $py -m desk.components.05_backtester --regression
& $py -m desk.components.09_telegram --dry-run
git -C 'C:\Users\Pc\Documents\Varsayılan Proje\desk' status --porcelain
```
Canlı doğrulama: https://ai-trading-desk-onurqlp-7179.vercel.app/ (tarayıcı konsol + 30 sn sayaç).

## Rapor şablonu (`gate2_dot_ic_qc_sonuc.md`)
| Alt ajan | PASS/FAIL/HOLD | Kanıt | Bulgu / öneri |
|---|---|---|---|
| 1 Görsel sadakat | | | |
| 2 Canlı veri | | | |
| 3 Finansal bütünlük | | | |
| 4 Güvenlik | | | |
| 5 Mobil + konsol | | | |
| 6 Durum + doküman | | | |

## Dot'a devir promptu (kopyala)
> Gate 1 tamamlandı: `desk/live/index.html`, `desk/live/panel.html`, `desk/live/state.json`
> ve `desk/components/10_daily_report.py` (`paper_log`) güncellendi, GitHub+Vercel yayında.
> `desk/dot_ic_qc.md` dosyasındaki **6 Astra 6.2 alt ajanı** ile çapraz QC yap; her ajan
> salt okunur olsun, `PASS/FAIL/HOLD + kanıt` üretsin, tek bir `gate2_dot_ic_qc_sonuc.md`
> raporunda topla. FAIL varsa yalnızca Gate 1 kapsamında düzelt ve ilgili alt ajanla
> tekrar doğrula. Bitince beni (Opencode/Hy4) Gate 3 için ≥12 alt ajan QC'ye davet et;
> sonrasında rezerve geç.
