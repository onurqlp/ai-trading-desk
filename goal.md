# goal.md — AI-Powered Crypto Research Desk

## Amaç
`Varsayılan Proje\desk\` altında, yalnızca **paper trading** yapan, gerçek
Binance/OKX/Bybit açık verisiyle çalışan modüler bir kripto araştırma masası
kurmak ve çalışan bir **canlı web paneli** yayınlamak.

## Öncelik sırası (kesin)
1. Çalışan canlı site (Vercel + GitHub) — ilk teslim.
2. Veri deposu + anomali + backtest + bağımsız doğrulama + paper motor.
3. Zamanlayıcı ve otomatik günlük rapor.
4. **Telegram projeden çıkarıldı** (kullanıcı kararı); yerine `live/state.json`
   GitHub/Vercel otomatik senkronu kuruldu (`auto_deploy.py`).

## Teslimatlar
- `desk/` (9 bileşen + `live/` + `storage.py` + `scheduler.py` + `auto_deploy.py` + `tests/`)
- `desk/CONTROL.md` — adım adım PASS/FAIL kontrol listesi
- `desk/goal.md` — bu dosya (≤4.000 karakter)
- Yayındaki canlı URL (Vercel) ve GitHub deposu
- Her bileşen için "nasıl doğrulanır" notu + çalıştırma kanıtı

## Değişmez kurallar
- Gerçek emir **yok**, fonlu hesap anahtarı **yok**, private API çağrısı **yok**.
- Risk limitleri AI'dan bağımsız, sabit ve salt okunur.
- Hiçbir performans rakamı uydurulmaz; her deney kayıtlı veriden üretilir.
- Komisyon, kayma, funding ve look-ahead kontrolü zorunlu.
- Sırlar depoya yazılmaz, yalnızca env.

## Başarı kriteri
- Canlı site HTTP 200, veri dolu, konsol hatası 0, 30 sn'de kendiliğinden güncellenir.
- 2026 mevcut ölçümleriyle regresyon geçer (524 × 8s mum, 8 parite; LINK 30g
  kârlı pencere %93,7; 50x iflas ~%99; cash&carry net +%1,49 notional).
- Backtest sonuçları out-of-sample + çoklu-test kontrolünden geçer; geçmeyen reddedilir.
- Tüm CONTROL.md adımları PASS.

## Gerçekçilik notu
Bu bir araştırma/izleme platformudur, kâr garantisi değildir. 2026 ölçümleri
her yeni adayın net maliyetler sonrası aşması gereken eşiği belirler.
