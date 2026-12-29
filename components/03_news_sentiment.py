"""Bilesen 03 — Public haber / duyuru duygusu (paper-only, anahtarsiz).

Kullanim:
    python -m desk.components.03_news_sentiment --once
    python -m desk.components.03_news_sentiment --once --limit 10

Kaynaklar (yalnizca acik RSS / public CMS, API anahtari yok):
    CoinDesk RSS, The Block RSS, Binance public announcements CMS.

Nasil dogrulanir:
    score("BTC surges to a record high")["score"] > 0 ve
    score("crypto plunge triggers mass liquidations")["score"] < 0 olur;
    score() deterministiktir ve [-1, 1] araligindadir;
    her haber ogesi title + url + timestamp_utc (UTC ISO) tasir;
    ag kapali / zaman asimi durumunda --once cokmez, status="offline"
    ve items=[] dondurur; --once state["news_sentiment"] kaydini yazar.
    Hicbir haber uydurulmaz: yalnizca cekilen kayitlar dondurulur.
"""

import argparse
import datetime as dt
import email.utils
import json
import re
import sys
import xml.etree.ElementTree as ET
import urllib.error
import urllib.request

from .. import config as C
from .. import storage as S

STATE_KEY = "news_sentiment"
TIMEOUT_SEC = 6
MAX_BYTES = 2_000_000
USER_AGENT = "ai-trading-desk/1.0 (public-news-only)"

FEEDS = (
    {
        "source": "CoinDesk",
        "kind": "rss",
        "url": "https://www.coindesk.com/arc/outboundfeeds/rss/",
    },
    {"source": "The Block", "kind": "rss", "url": "https://www.theblock.co/rss.xml"},
    {
        "source": "Binance Announcements",
        "kind": "binance_cms",
        "url": (
            "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
            "?type=1&pageNo=1&pageSize=20"
        ),
    },
)

POSITIVE_WORDS = frozenset(
    {
        # English
        "surge",
        "surges",
        "surged",
        "rally",
        "rallies",
        "rallied",
        "gain",
        "gains",
        "jump",
        "jumps",
        "jumped",
        "rise",
        "rises",
        "rose",
        "soar",
        "soars",
        "soared",
        "bullish",
        "breakout",
        "upgrade",
        "upgrades",
        "approval",
        "approves",
        "adoption",
        "record",
        "profit",
        "profits",
        "recover",
        "recovers",
        "recovery",
        "rebound",
        "rebounds",
        "strong",
        "stronger",
        "buy",
        "inflow",
        "inflows",
        "expand",
        "expansion",
        "partnership",
        "launch",
        "launches",
        "positive",
        "boom",
        "optimism",
        "relief",
        "growth",
        "grows",
        "climb",
        "climbs",
        "higher",
        "ease",
        "eases",
        "grants",
        "license",
        "boost",
        "whale",
        "accumulation",
        "success",
        "milestone",
        "support",
        # Turkish
        "yükseliş",
        "yükseldi",
        "yükselir",
        "artış",
        "arttı",
        "ralli",
        "kazanç",
        "kâr",
        "kar",
        "boğa",
        "toparlanma",
        "toparlandı",
        "onay",
        "onaylandı",
        "benimseme",
        "rekor",
        "güçlü",
        "pozitif",
        "alım",
        "giriş",
        "büyüme",
        "büyüdü",
        "ortaklık",
        "lansman",
        "sıçradı",
        "fırladı",
        "iyileşme",
        "yükselme",
        "tırmanış",
        "tırmandı",
        "destek",
        "başarı",
        "olumlu",
    }
)

NEGATIVE_WORDS = frozenset(
    {
        # English
        "plunge",
        "plunges",
        "plunged",
        "crash",
        "crashes",
        "crashed",
        "drop",
        "drops",
        "dropped",
        "fall",
        "falls",
        "fell",
        "decline",
        "declines",
        "declined",
        "slide",
        "slides",
        "slid",
        "bearish",
        "breakdown",
        "liquidation",
        "liquidations",
        "liquidated",
        "hack",
        "hacked",
        "exploit",
        "exploited",
        "ban",
        "banned",
        "lawsuit",
        "fraud",
        "loss",
        "losses",
        "sell",
        "selloff",
        "outflow",
        "outflows",
        "warning",
        "warns",
        "risk",
        "risks",
        "negative",
        "down",
        "lower",
        "prison",
        "illegal",
        "halts",
        "cease",
        "shuts",
        "shutdown",
        "sunsets",
        "indicted",
        "losing",
        "bankruptcy",
        "fear",
        "panic",
        "debt",
        "insolvency",
        "delist",
        "delisted",
        "slump",
        "tumble",
        "tumbled",
        "dip",
        "rejection",
        "rejected",
        "weak",
        "weaker",
        "collapse",
        "collapsed",
        "scam",
        "theft",
        "stolen",
        "lawsuit",
        "fine",
        "fined",
        "halt",
        "halted",
        # Turkish
        "düşüş",
        "düştü",
        "düşer",
        "çöküş",
        "çöktü",
        "kayıp",
        "zarar",
        "likidasyon",
        "likide",
        "saldırı",
        "saldırıldı",
        "yasak",
        "yasaklandı",
        "dava",
        "satış",
        "çıkış",
        "negatif",
        "ayı",
        "panik",
        "uyarı",
        "risk",
        "zayıf",
        "reddedildi",
        "iflas",
        "gerileme",
        "geriledi",
        "kırılma",
        "dolandırıcılık",
        "hırsızlık",
        "durduruldu",
        "olumsuz",
    }
)

# Regex: Unicode harfleri (Turkce dahil) ve rakamlar; cumle/paragraf sinirlariyla calisir.
TOKEN_RE = re.compile(r"[a-zçğıöşüâîû0-9]+", re.UNICODE)


class Sentiment(dict):
    """JSON-serifis dict; ayrica (score, label) demeti ve sayisal karsilastirma destekler."""

    def __getitem__(self, key):
        if key == 0:
            return self["score"]
        if key == 1:
            return self["label"]
        return super().__getitem__(key)

    def __float__(self):
        return float(self["score"])

    def __lt__(self, other):
        return float(self) < float(other)

    def __le__(self, other):
        return float(self) <= float(other)

    def __gt__(self, other):
        return float(self) > float(other)

    def __ge__(self, other):
        return float(self) >= float(other)


def score(text):
    """Deterministik sozluk tabanli duygu skoru: {"score": [-1,1], "label": ...}."""
    tokens = TOKEN_RE.findall(str(text or "").casefold())
    pos = sorted({t for t in tokens if t in POSITIVE_WORDS})
    neg = sorted({t for t in tokens if t in NEGATIVE_WORDS})
    denom = len(pos) + len(neg)
    value = 0.0 if denom == 0 else (len(pos) - len(neg)) / denom
    value = max(-1.0, min(1.0, round(value, 4)))
    label = "positive" if value > 0.2 else ("negative" if value < -0.2 else "neutral")
    return Sentiment(
        {
            "score": value,
            "label": label,
            "positive_hits": pos,
            "negative_hits": neg,
        }
    )


def _utc_iso(value):
    """datetime / epoch(ms|sn) / RFC-2822 degerini UTC ISO '...Z'ye cevirir; hata->None."""
    try:
        if isinstance(value, dt.datetime):
            d = value
        elif isinstance(value, (int, float)):
            sec = value / 1000.0 if value > 1e11 else float(value)
            d = dt.datetime.fromtimestamp(sec, tz=dt.timezone.utc)
        elif isinstance(value, str) and value.strip():
            try:
                d = email.utils.parsedate_to_datetime(value.strip())
            except (TypeError, ValueError, IndexError):
                d = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        else:
            return None
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as r:
        if getattr(r, "status", 200) != 200:
            raise RuntimeError(f"HTTP {r.status}")
        return r.read(MAX_BYTES)


def _local_tag(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _parse_rss(raw, source):
    root = ET.fromstring(raw)
    out = []
    for elem in root.iter():
        if _local_tag(elem.tag) != "item":
            continue
        fields = {}
        for child in elem:
            fields[_local_tag(child.tag)] = (child.text or "").strip()
        title = fields.get("title", "")
        url = fields.get("link", "")
        ts = _utc_iso(
            fields.get("pubdate") or fields.get("published") or fields.get("dc:date")
        )
        if not title or not url.startswith("http") or ts is None:
            continue  # eksik baslik/URL/zaman damgasi olan kayit uydurulmaz
        out.append(
            {
                "source": source,
                "title": title[:300],
                "url": url,
                "source_url": url,
                "timestamp_utc": ts,
                "snippet": (fields.get("description") or "")[:400],
            }
        )
    return out


def _parse_binance_cms(raw, source):
    data = json.loads(raw.decode("utf-8", errors="replace"))
    out = []
    catalogs = (data.get("data") or {}).get("catalogs") or []
    for catalog in catalogs:
        for art in catalog.get("articles") or []:
            title = str(art.get("title") or "").strip()
            url = art.get("url") or art.get("link")
            if not url and art.get("code"):
                url = f"https://www.binance.com/en/support/announcement/{art['code']}"
            ts = _utc_iso(art.get("releaseDate") or art.get("publishDate"))
            if (
                not title
                or not isinstance(url, str)
                or not url.startswith("http")
                or ts is None
            ):
                continue
            out.append(
                {
                    "source": source,
                    "title": title[:300],
                    "url": url,
                    "source_url": url,
                    "timestamp_utc": ts,
                    "snippet": str(art.get("summary") or "")[:400],
                }
            )
    return out


LAST_STATUS = {"status": "idle", "sources": {}, "checked_utc": None}


def _collect_with_status(limit=20):
    items = []
    seen = set()
    by_source = {}
    n_ok = 0
    for feed in FEEDS:
        name, url, kind = feed["source"], feed["url"], feed["kind"]
        try:
            raw = _fetch(url)
            parsed = (
                _parse_rss(raw, name)
                if kind == "rss"
                else _parse_binance_cms(raw, name)
            )
            n_ok += 1
            by_source[name] = {"status": "ok", "n_fetched": len(parsed)}
        except (
            urllib.error.URLError,
            urllib.error.HTTPError,
            TimeoutError,
            OSError,
            ValueError,
            ET.ParseError,
            KeyError,
            TypeError,
        ) as exc:
            parsed = []
            by_source[name] = {"status": "error", "error": f"{type(exc).__name__}"}
        for item in parsed:
            if item["url"] in seen:
                continue
            seen.add(item["url"])
            s = score(f"{item['title']} {item['snippet']}")
            item["score"] = s["score"]
            item["label"] = s["label"]
            items.append(item)
    items.sort(key=lambda x: x["timestamp_utc"], reverse=True)
    items = items[: max(0, int(limit))]
    status = (
        "ok" if n_ok == len(FEEDS) and items else ("partial" if items else "offline")
    )
    LAST_STATUS.clear()
    LAST_STATUS.update(
        {
            "status": status,
            "sources": by_source,
            "checked_utc": dt.datetime.now(dt.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "n_items": len(items),
        }
    )
    return items, dict(LAST_STATUS)


def collect(limit=20):
    """Canli public kaynaklardan haber toplar; ag hatasinda [] dondurur (cokmez)."""
    items, _ = _collect_with_status(limit=limit)
    return items


def run(limit=20):
    """Toplar, skorlar ve ozet + status + items dondurur; state'e yazmaz."""
    items, status = _collect_with_status(limit=limit)
    counts = {"positive": 0, "negative": 0, "neutral": 0}
    for it in items:
        counts[it["label"]] = counts.get(it["label"], 0) + 1
    mean_score = (
        round(sum(it["score"] for it in items) / len(items), 4) if items else 0.0
    )
    return {
        "utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": status["status"],
        "sources": status["sources"],
        "checked_utc": status["checked_utc"],
        "n_items": len(items),
        "label_counts": counts,
        "mean_score": mean_score,
        "items": items,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Public news sentiment (paper-only)")
    ap.add_argument("--once", action="store_true", help="tek tarama + state kaydi")
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()
    result = run(limit=a.limit)
    try:
        S.set_state(STATE_KEY, result)
        result["state_write"] = "ok"
    except Exception as exc:
        result["state_write"] = f"error:{type(exc).__name__}"
    summary = {k: v for k, v in result.items() if k != "items"}
    summary["items"] = [
        {
            "source": it["source"],
            "title": it["title"],
            "url": it["url"],
            "timestamp_utc": it["timestamp_utc"],
            "score": it["score"],
            "label": it["label"],
        }
        for it in result["items"]
    ]
    summary["state_key"] = STATE_KEY
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
