"""Pipeline entry point: python -m app.main [--dry-run] [--discover-only]"""
import argparse
import logging
import os
import sys
from pathlib import Path

import yaml

from . import validation as v
from .ai import BudgetExceeded, Claude
from .blogger import Blogger, BloggerAuthError
from .discovery import discover
from .ranking import cluster, merge, rank
from .research import research
from .storage import Store

log = logging.getLogger("engine")


def env(name: str) -> str:
    val = os.environ.get(name)
    if not val:
        sys.exit(f"missing environment variable {name}")
    return val


def write_summary(lines: list[str]):
    text = "\n".join(lines) + "\n"
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
    print(text)


def process(story, cfg, claude, store, blogger, existing, dry_run, summary) -> bool:
    """Research → write → check → verify → draft. Returns True if an article was produced."""
    g = cfg["generation"]
    urls = [c["url"] for c in story["members"]]
    sources = research(story, g["max_sources_per_article"])
    if len(sources) < g["min_sources_per_article"]:
        log.info("skip (only %d usable sources): %s", len(sources), story["headline"])
        return False

    draft = claude.write(story["topic"], sources)
    problems = v.check(draft, sources, cfg)
    claims = [] if problems else claude.verify(draft, sources)
    if problems or claims:
        log.info("regenerating once: %s", problems + claims)
        draft = claude.write(story["topic"], sources, fix=problems + claims)
        problems = v.check(draft, sources, cfg)
        claims = [] if problems else claude.verify(draft, sources)

    def record(status, error=None, **kw):
        if not dry_run:  # dry runs must not block the real run from using the story
            store.record_article(title=draft.title, headline=story["headline"], topic=story["topic"], status=status,
                                 source_urls=urls, error=error, **kw)

    if problems:
        record("rejected", "; ".join(problems))
        summary.append(f"- ❌ Rejected **{draft.title}** — {'; '.join(problems)}")
        return False
    if claims and g["on_unsupported_claims"] == "reject":
        record("rejected", "unsupported: " + "; ".join(claims))
        summary.append(f"- ❌ Rejected **{draft.title}** — {len(claims)} unsupported claims")
        return False
    if v.is_duplicate(draft.title, existing):
        record("duplicate")
        summary.append(f"- ⏭️ Duplicate of an existing post: **{draft.title}**")
        return False

    label_map = {t["name"]: t["label"] for t in cfg["topics"]}
    content = v.finish_html(draft, sources, claims)
    labels = v.labels(label_map[story["topic"]], draft.labels, g["max_labels"])
    slug = v.slugify(draft.permalink_slug)

    if dry_run:
        out = Path("out")
        out.mkdir(exist_ok=True)
        f = out / f"{slug or 'article'}.html"
        f.write_text(f"<!doctype html><meta charset=utf-8><title>{draft.title}</title>"
                     f"<h1 dir=rtl>{draft.title}</h1>{content}", encoding="utf-8")
        where = f"`{f}` (dry run)"
    else:
        post_id, edit_url = blogger.insert_draft(draft.title, content, labels)
        record("draft", blogger_post_id=post_id, edit_url=edit_url, permalink_slug=slug)
        where = f"[edit draft]({edit_url})"

    existing.append(draft.title)
    summary += [
        f"- ✅ **{draft.title}** — {where}",
        f"  - Custom permalink: `{slug}`",
        f"  - Search description: {draft.search_description}",
        f"  - Labels: {', '.join(labels)}",
        f"  - Sources: {len(draft.sources)}" + (f" · ⚠️ {len(claims)} unverified claims flagged in the draft" if claims else ""),
    ]
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="generate but do not post to Blogger")
    ap.add_argument("--discover-only", action="store_true", help="print ranked stories, no AI calls")
    ap.add_argument("--config", default="config/topics.yaml")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    g = cfg["generation"]
    store = Store()
    run_id = store.start_run()
    summary = ["## Arabic Content Engine run" + (" (dry run)" if args.dry_run else "")]
    outcome, code = "ok", 0
    try:
        limit = min(g["max_articles_per_run"], g["max_articles_per_day"] - store.drafts_today())
        if limit <= 0 and not args.discover_only:
            summary.append("Daily draft limit reached; nothing to do.")
            return
        stories = rank(cluster(discover(cfg), cfg["discovery"]["cluster_similarity"]),
                       cfg["topics"], g["min_sources_per_article"])
        if args.discover_only:
            summary += [f"- {s['score']:.2f} [{s['topic']}] {s['headline']} "
                        f"({len(s['members'])} articles)" for s in stories[:20]]
            return

        blogger = None if args.dry_run else Blogger(
            env("BLOGGER_BLOG_ID"), env("GOOGLE_CLIENT_ID"), env("GOOGLE_CLIENT_SECRET"), env("GOOGLE_REFRESH_TOKEN"))
        existing = store.recent_titles() + (blogger.existing_titles() if blogger else [])
        claude = Claude(cfg, store)
        # Fuzzy titles miss rewritten headlines of the same event; one small Claude call fixes grouping + cross-run dedup.
        top = stories[:30]
        groups = claude.group([s["headline"] for s in top], store.recent_headlines())
        stories = rank(merge(top, groups.same_story_groups, groups.already_covered),
                       cfg["topics"], g["min_sources_per_article"])

        made, tried = 0, 0
        for story in stories:
            if made >= limit or tried >= limit * 5:
                break
            if store.known_urls(c["url"] for c in story["members"]):
                continue  # story already covered (or already failed)
            tried += 1
            try:
                made += process(story, cfg, claude, store, blogger, existing, args.dry_run, summary)
            except (BudgetExceeded, BloggerAuthError):
                raise
            except Exception as e:  # one bad story must not stop the run
                log.exception("story failed: %s", story["headline"])
                if not args.dry_run:
                    store.record_article(title=None, headline=story["headline"], topic=story["topic"], status="failed",
                                         source_urls=[c["url"] for c in story["members"]], error=str(e)[:500])
                summary.append(f"- ❌ Failed: {story['headline']} — {str(e)[:200]}")
        summary.append(f"\n{made} article(s) produced from {len(stories)} ranked stories.")
    except BudgetExceeded as e:
        outcome = "budget"
        summary.append(f"⏸️ Stopped: {e}")
    except BloggerAuthError as e:
        outcome, code = "auth_error", 1
        summary.append(f"🔑 Blogger auth failed: {e}")
    except Exception as e:
        outcome, code = "error", 1
        log.exception("run failed")
        summary.append(f"💥 Run failed: {e}")
    finally:
        store.finish_run(run_id, outcome, "\n".join(summary)[:4000])
        write_summary(summary)
    sys.exit(code)


if __name__ == "__main__":
    main()
