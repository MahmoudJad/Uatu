"""Collect candidate articles. Google News = discovery signal only; GDELT + feeds = fetchable URLs."""
import logging
import time
from calendar import timegm
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus, urlsplit

import feedparser

from . import net

log = logging.getLogger(__name__)


def _cand(topic, title, url, publisher, published, source, fetchable):
    return {"topic": topic["name"], "title": title.strip(), "url": url, "publisher": publisher.strip(),
            "published": published, "source": source, "fetchable": fetchable}


def _entry_time(e):
    t = e.get("published_parsed") or e.get("updated_parsed")
    return datetime.fromtimestamp(timegm(t), timezone.utc) if t else None


def google_news(topic, limit):
    out = []
    for kw in topic["keywords"]:
        url = f"https://news.google.com/rss/search?q={quote_plus(kw)}+when:2d&hl=en-US&gl=US&ceid=US:en"
        feed = feedparser.parse(net.get(url).content)
        for e in feed.entries[:limit]:
            publisher = e.get("source", {}).get("title", "")
            title = e.title.removesuffix(f" - {publisher}") if publisher else e.title
            out.append(_cand(topic, title, e.link, publisher, _entry_time(e), "gnews", False))
    return out


def gdelt(topic, limit, lookback_hours):
    terms = " OR ".join(k if k.isalnum() else f'"{k}"' for k in topic["keywords"])  # GDELT rejects bare dashes etc.
    query = f"({terms})" if len(topic["keywords"]) > 1 else terms
    r = net.get("https://api.gdeltproject.org/api/v2/doc/doc", params={
        "query": f"{query} sourcelang:english", "mode": "artlist", "format": "json",
        "maxrecords": limit, "timespan": f"{lookback_hours}h", "sort": "datedesc",
    })
    try:
        articles = r.json().get("articles", [])
    except ValueError:  # GDELT answers plain-text errors (bad query, rate limit) with HTTP 200
        log.warning("GDELT said: %s", r.text[:200])
        return []
    return [
        _cand(topic, a["title"], a["url"], a.get("domain", ""),
              datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc),
              "gdelt", True)
        for a in articles
    ]


def feeds(topic, feed_urls):
    out = []
    kws = [k.lower() for k in topic["keywords"]]
    for url in feed_urls:
        try:
            feed = feedparser.parse(net.get(url).content)
        except Exception as e:
            log.warning("feed %s failed: %s", url, e)
            continue
        publisher = feed.feed.get("title") or urlsplit(url).netloc
        for e in feed.entries:
            text = f"{e.get('title', '')} {e.get('summary', '')}".lower()
            if any(k in text for k in kws):
                out.append(_cand(topic, e.title, e.link, publisher, _entry_time(e), "feed", True))
    return out


def discover(cfg) -> list[dict]:
    d = cfg["discovery"]
    cutoff = datetime.now(timezone.utc) - timedelta(hours=d["lookback_hours"])
    out = []
    for i, topic in enumerate(cfg["topics"]):
        if i:
            time.sleep(6)  # GDELT allows ~1 request per 5 seconds
        for name, fn in (("gnews", lambda: google_news(topic, d["max_candidates_per_topic"])),
                         ("gdelt", lambda: gdelt(topic, d["max_candidates_per_topic"], d["lookback_hours"])),
                         ("feeds", lambda: feeds(topic, cfg.get("feeds") or []))):
            try:
                found = fn()
            except Exception as e:  # one dead source must not stop the run
                log.warning("%s failed for %s: %s", name, topic["name"], e)
                continue
            out += [c for c in found if c["published"] is None or c["published"] >= cutoff]
    log.info("discovered %d candidates", len(out))
    return out
