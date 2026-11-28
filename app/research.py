"""Fetch source pages (robots.txt respected) and extract article text."""
import logging
from functools import cache
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import trafilatura

from . import net
from .ranking import domain

log = logging.getLogger(__name__)
MIN_WORDS, MAX_WORDS = 300, 2500


@cache
def _robots(origin: str) -> RobotFileParser | None:
    rp = RobotFileParser()
    try:
        rp.parse(net.get(f"{origin}/robots.txt").text.splitlines())
    except Exception:
        return None  # no robots.txt (or unreachable) = no restrictions
    return rp


def allowed(url: str) -> bool:
    p = urlsplit(url)
    rp = _robots(f"{p.scheme}://{p.netloc}")
    return rp is None or rp.can_fetch(net.USER_AGENT, url)


def extract(url: str) -> str | None:
    if not allowed(url):
        log.info("robots.txt disallows %s", url)
        return None
    try:
        html = net.get(url).text
    except Exception as e:
        log.info("fetch failed %s: %s", url, e)
        return None
    text = trafilatura.extract(html, include_comments=False, include_tables=False) or ""
    words = text.split()
    return " ".join(words[:MAX_WORDS]) if len(words) >= MIN_WORDS else None


def research(story: dict, max_sources: int) -> list[dict]:
    """One usable source per domain, up to max_sources."""
    sources, used = [], set()
    for c in story["members"]:
        d = domain(c["url"])
        if not c["fetchable"] or d in used:
            continue
        text = extract(c["url"])
        if text:
            used.add(d)
            sources.append({"title": c["title"], "publisher": c["publisher"] or d, "url": c["url"],
                            "published_at": c["published"].date().isoformat() if c["published"] else None,
                            "text": text})
        if len(sources) >= max_sources:
            break
    return sources
