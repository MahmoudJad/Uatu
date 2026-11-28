"""Group candidates into story clusters and score them."""
import math
from datetime import datetime, timezone
from urllib.parse import urlsplit

from rapidfuzz import fuzz

from .storage import normalize_url


def domain(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def cluster(candidates: list[dict], threshold: int) -> list[list[dict]]:
    # shortcut: greedy title matching, English titles only; upgrade to embeddings if clusters look wrong.
    clusters: list[list[dict]] = []
    seen = set()
    for c in sorted(candidates, key=lambda c: c["published"] or datetime.min.replace(tzinfo=timezone.utc),
                    reverse=True):
        key = normalize_url(c["url"])
        if key in seen:
            continue
        seen.add(key)
        for cl in clusters:
            if cl[0]["topic"] == c["topic"] and fuzz.token_set_ratio(cl[0]["title"], c["title"]) >= threshold:
                cl.append(c)
                break
        else:
            clusters.append([c])
    return clusters


def merge(stories: list[dict], groups: list[list[int]], covered: list[int]) -> list[list[dict]]:
    """Apply Claude's grouping: merge same-story clusters, drop already-covered ones. Returns clusters."""
    n, drop, used, out = len(stories), set(covered), set(), []
    for g in groups:
        idx = [i for i in dict.fromkeys(g) if 0 <= i < n and i not in used]  # model output: bounds-check
        used.update(idx)
        if idx and not drop.intersection(idx):
            out.append([m for i in idx for m in stories[i]["members"]])
    out += [s["members"] for i, s in enumerate(stories) if i not in used and i not in drop]
    return out


def fetchable_domains(cl) -> set[str]:
    return {domain(c["url"]) for c in cl if c["fetchable"]}


def rank(clusters, topics, min_sources, now=None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    kws = {t["name"]: [k.lower() for k in t["keywords"]] for t in topics}
    max_cov = max((len({c["publisher"].lower() for c in cl}) for cl in clusters), default=1)
    ranked = []
    for cl in clusters:
        fetchable = fetchable_domains(cl)
        if len(fetchable) < min_sources:
            continue
        titles = " ".join(c["title"].lower() for c in cl)
        relevance = 1.0 if any(k in titles for k in kws[cl[0]["topic"]]) else 0.5
        coverage = len({c["publisher"].lower() for c in cl}) / max_cov
        newest = max((c["published"] for c in cl if c["published"]), default=now)
        age_h = max((now - newest).total_seconds() / 3600, 0)
        recency = math.exp(-age_h * math.log(2) / 12)  # half-life 12h
        diversity = min(1.0, len(fetchable) / min_sources)
        score = 0.35 * relevance + 0.30 * coverage + 0.25 * recency + 0.10 * diversity
        ranked.append({"topic": cl[0]["topic"], "headline": cl[0]["title"], "score": round(score, 3),
                       "members": cl})
    return sorted(ranked, key=lambda r: r["score"], reverse=True)
