"""Bilesen 10 — Otomatik gunluk arastirma raporu (markdown + live state).

Tum sayilar DuckDB tablolarindan okunur; hiczbir sonuc uydurulmaz.
Kullanim:
    python -m desk.components.10_daily_report --build
"""

import argparse
import datetime as dt
import json

from .. import config as C
from .. import storage as S

TR = dt.timezone(dt.timedelta(hours=3))


def build(con=None):
    own = con is None
    con = con or S.connect()
    now_tr = dt.datetime.now(TR)
    q = lambda s: con.execute(s).fetchone()[0]
    n_anom = q("SELECT count(*) FROM anomalies")
    n_exp = q("SELECT count(*) FROM experiments")
    n_acc = q("SELECT count(*) FROM experiments WHERE verdict='ACCEPT'")
    n_rej = q("SELECT count(*) FROM experiments WHERE verdict='REJECT'")
    n_paper = q("SELECT count(*) FROM paper_orders")
    n_candles = q("SELECT count(*) FROM candles")
    n_fund = q("SELECT count(*) FROM funding")
    anoms = con.execute(
        "SELECT symbol, kind, value FROM anomalies ORDER BY ts_ms DESC LIMIT 8"
    ).fetchall()
    lines = [
        "# AI TRADING DESK — GÜNLÜK RAPOR",
        "",
        f"| Alan | Değer |",
        f"|---|---|",
        f"| Tarih (TR) | {now_tr.strftime('%Y-%m-%d %H:%M:%S')} |",
        f"| Nitelik | paper-only araştırma/izleme; yatırım tavsiyesi değildir |",
        f"| Kayıtlı 8s mum / funding | {n_candles} / {n_fund} |",
        f"| Anomali kaydı | {n_anom} |",
        f"| Deney (toplam / kabul / red) | {n_exp} / {n_acc} / {n_rej} |",
        f"| Paper emir | {n_paper} (gerçek emir 0) |",
        "",
        "## Son Anomaliler",
        "",
    ]
    if anoms:
        for sym, kind, val in anoms:
            lines.append(f"- **{sym}** · {kind} · {val}")
    else:
        lines.append("- Eşik aşan anomali kaydı yok.")
    lines += [
        "",
        "## Doğrulama Kapısı",
        "",
        "Her aday strateji out-of-sample, maliyet (2x), çoklu-test (Bonferroni) ve "
        "parametre hassasiyeti kontrollerinden geçmek zorundadır; geçemeyen REJECT edilir.",
        "",
        "> Canlı piyasa paneli: https://ai-trading-desk-onurqlp-7179.vercel.app/",
    ]
    md = "\n".join(lines) + "\n"
    day = now_tr.strftime("%Y-%m-%d")
    path = C.REPORTS / f"daily_{day}.md"
    path.write_text(md, encoding="utf-8")
    con.execute(
        "INSERT INTO reports VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET content_md=excluded.content_md",
        (f"daily_{day}", now_tr.strftime("%Y-%m-%d %H:%M:%S TR"), md),
    )
    wallet = None
    try:
        import importlib

        wallet = importlib.import_module("desk.paper_wallet").snapshot(con=con)
    except Exception:
        wallet = None
    plog = []
    for r in con.execute(
        "SELECT ts_ms, symbol, side, qty*price FROM paper_orders ORDER BY ts_ms DESC LIMIT 5"
    ).fetchall():
        ts = dt.datetime.fromtimestamp(r[0] / 1000, TR).strftime("%H:%M")
        plog.append({"t": ts, "sym": r[1], "side": r[2], "notional": r[3]})
    state = {
        "wallet": wallet,
        "paper_log": plog,
        "updated_tr": now_tr.strftime("%Y-%m-%d %H:%M:%S TR"),
        "last_scan": now_tr.strftime("%Y-%m-%d %H:%M:%S TR"),
        "experiments": n_exp,
        "accepted": n_acc,
        "rejected": n_rej,
        "anomalies": n_anom,
        "paper_orders": n_paper,
        "paper_note": f"{n_paper} paper emir · gerçek emir 0",
        "last_report": f"daily_{day}.md",
    }
    S.set_state("daily_report", state)
    sp = C.LIVE / "state.json"
    sp.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if own:
        con.close()
    return state, path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    a = ap.parse_args()
    st, path = build()
    print(json.dumps({"state": st, "path": str(path)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
