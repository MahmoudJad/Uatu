"""Deterministic quality gates and HTML finishing. Claude's output is untrusted input here."""
import html
import re

import nh3
from rapidfuzz import fuzz

from .ai import ArticleDraft
from .storage import normalize_url

ALLOWED_TAGS = {"h2", "h3", "p", "ul", "ol", "li", "blockquote", "strong", "em", "a", "div"}
ALLOWED_ATTRS = {"a": {"href", "title"}, "div": {"dir"}}
ARABIC = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
LETTER = re.compile(r"[^\W\d_]")
QUOTE = re.compile(r"[«\"“]([^«»\"“”]+)[»\"”]")
MAX_LABEL_CHARS = 190  # Blogger rejects posts whose labels total ~200 characters


def text_of(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", fragment))


def arabic_ratio(text: str) -> float:
    letters = LETTER.findall(text)
    return len(ARABIC.findall(text)) / len(letters) if letters else 0.0


def check(draft: ArticleDraft, sources: list[dict], cfg: dict) -> list[str]:
    """Return a list of problems; empty means the draft passes."""
    g = cfg["generation"]
    body = text_of(draft.content_html)
    problems = []
    if arabic_ratio(draft.title) < 0.7 or arabic_ratio(body) < 0.7:
        problems.append("title or body is not mainly Arabic")
    words = len(body.split())
    if not 0.7 * g["target_word_count"] <= words <= 1.3 * g["target_word_count"]:
        problems.append(f"word count {words} outside ±30% of {g['target_word_count']}")
    if draft.content_html.lower().count("<h2") < 3:
        problems.append("fewer than 3 <h2> sections")
    fetched = {normalize_url(s["url"]) for s in sources}
    cited = {normalize_url(s.url) for s in draft.sources}
    if cited - fetched:
        problems.append(f"cites URLs we never fetched: {sorted(cited - fetched)}")
    if len(cited & fetched) < g["min_sources_per_article"]:
        problems.append(f"uses {len(cited & fetched)} sources, need {g['min_sources_per_article']}")
    corpus = " ".join(" ".join(s["text"].split()) for s in sources)
    for q in QUOTE.findall(body):
        q = " ".join(q.split())
        if len(q.split()) >= 4 and q not in corpus:  # short quoted terms are fine
            problems.append(f"quote not found verbatim in any source: «{q[:80]}»")
    return problems


def is_duplicate(title: str, existing: list[str], threshold=85) -> bool:
    return any(fuzz.token_set_ratio(title, t) >= threshold for t in existing)


def slugify(s: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")[:60].rstrip("-")


def labels(topic_label: str, extra: list[str], max_labels: int) -> list[str]:
    out, total = [], 0
    for lbl in [topic_label, *extra]:
        lbl = re.sub(r"[,<>&\"]", " ", lbl).strip()[:40].strip()
        if not lbl or lbl in out or len(out) >= max_labels or total + len(lbl) > MAX_LABEL_CHARS:
            continue
        out.append(lbl)
        total += len(lbl)
    return out


def finish_html(draft: ArticleDraft, sources: list[dict], warnings: list[str]) -> str:
    """Sanitize model HTML, append the sources list built from what we really fetched, wrap RTL."""
    used = {normalize_url(s.url) for s in draft.sources}
    items = "".join(
        f'<li><a href="{html.escape(s["url"])}" rel="nofollow noopener">{html.escape(s["title"])}</a> — {html.escape(s["publisher"])}</li>'
        for s in sources if normalize_url(s["url"]) in used
    )
    warn = ""
    if warnings:
        lis = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
        warn = ('<div style="border:2px solid #c00;padding:8px;color:#c00">'
                f"<strong>تنبيه للمراجع — احذف هذا الصندوق قبل النشر.</strong> "
                f"ادعاءات لم يتحقق منها في المصادر:<ul>{lis}</ul></div>")
    body = nh3.clean(draft.content_html, tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRS,
                     url_schemes={"http", "https"}, link_rel="nofollow noopener")
    # The warning box is our own trusted markup, so it is added after sanitizing.
    return f'<div dir="rtl">{warn}{body}<h2>المصادر</h2><ul>{items}</ul></div>'
