from datetime import datetime, timedelta, timezone

from app import validation as v
from app.ai import ArticleDraft, Source
from app.ranking import cluster, merge, rank
from app.storage import Store, normalize_url

CFG = {"generation": {"target_word_count": 100, "min_sources_per_article": 3}}
SRC_TEXT = "The company said revenue grew strongly this quarter according to the report " * 5
SOURCES = [{"title": f"T{i}", "publisher": f"P{i}", "url": f"https://site{i}.com/a?utm_source=x",
            "published_at": None, "text": SRC_TEXT} for i in range(3)]
PARA = "<p>" + "هذا نص عربي تجريبي يتحدث عن التقنية الحديثة وتطورها السريع في المنطقة " * 3 + "</p>"
BODY = "".join(f"<h2>قسم {i}</h2>{PARA}" for i in range(3))


def draft(**kw):
    base = dict(title="عنوان عربي للمقال", permalink_slug="Some Slug!", search_description="وصف",
                content_html=BODY, labels=["تقنية"],
                sources=[Source(title=s["title"], publisher=s["publisher"], url=s["url"], published_at=None)
                         for s in SOURCES])
    return ArticleDraft(**{**base, **kw})


def test_good_draft_passes():
    assert v.check(draft(), SOURCES, CFG) == []


def test_rejects_unfetched_source_and_fake_quote():
    d = draft(content_html=BODY + "<p>وقال «هذا اقتباس مختلق لا يوجد في المصادر»</p>",
              sources=draft().sources[:2] + [Source(title="x", publisher="x", url="https://evil.com", published_at=None)])
    problems = " ".join(v.check(d, SOURCES, CFG))
    assert "never fetched" in problems and "quote not found" in problems and "need 3" in problems


def test_rejects_english_and_short():
    problems = " ".join(v.check(draft(title="English title", content_html="<h2>a</h2><p>short</p>"), SOURCES, CFG))
    assert "not mainly Arabic" in problems and "word count" in problems and "<h2>" in problems


def test_finish_html_sanitizes_and_appends_sources():
    out = v.finish_html(draft(content_html=BODY + '<script>alert(1)</script><a href="javascript:x">j</a>'),
                        SOURCES, ["ادعاء"])
    assert "<script" not in out and "javascript:" not in out
    assert out.count('rel="nofollow noopener"') >= 3 and "المصادر" in out and "تنبيه" in out


def test_labels_slug_duplicate():
    assert v.labels("الذكاء الاصطناعي", ["الذكاء الاصطناعي", "x" * 200, "OpenAI"], 6) == \
        ["الذكاء الاصطناعي", "x" * 40, "OpenAI"]
    assert v.slugify("Some Slug! -- Here") == "some-slug-here"
    assert v.is_duplicate("شركة تطلق نموذجا جديدا", ["شركة تطلق نموذجا جديدا اليوم"])


def test_store_dedup(tmp_path):
    s = Store(tmp_path / "s.db")
    s.record_article(title="t", topic="AI", status="draft", source_urls=["https://www.a.com/x/?utm_medium=y"])
    assert s.known_urls(["http://a.com/x"]) == {normalize_url("http://a.com/x")}
    assert s.drafts_today() == 1 and s.known_urls(["https://b.com"]) == set()


def test_cluster_and_rank():
    now = datetime.now(timezone.utc)
    def c(title, url, fetchable=True, h=1):
        return {"topic": "AI", "title": title, "url": url, "publisher": url.split("/")[2],
                "published": now - timedelta(hours=h), "source": "x", "fetchable": fetchable}
    cands = [c("OpenAI releases new GPT model today", f"https://n{i}.com/a") for i in range(3)] + \
            [c("Unrelated cloud pricing news story", "https://z.com/b")]
    cl = cluster(cands, 70)
    assert sorted(len(x) for x in cl) == [1, 3]
    ranked = rank(cl, [{"name": "AI", "keywords": ["gpt"]}], min_sources=3)
    assert len(ranked) == 1 and ranked[0]["score"] > 0.9


def test_merge_groups_and_drops_covered():
    st = [{"members": [i]} for i in range(5)]
    # group 0+2, group 3+4 contains covered 4 -> dropped; out-of-range index ignored
    assert merge(st, [[0, 2, 99], [3, 4]], [4]) == [[0, 2], [1]]


def test_process_end_to_end(tmp_path, monkeypatch):
    from app import main
    store = Store(tmp_path / "s.db")
    calls = {"write": 0}

    class FakeClaude:
        def write(self, topic, sources, fix=None):
            calls["write"] += 1
            return draft()
        def verify(self, d, sources):
            return [] if calls["write"] > 1 else ["ادعاء غير مدعوم"]  # first draft fails, rewrite passes

    class FakeBlogger:
        posted = []
        def insert_draft(self, title, content, labels):
            self.posted.append((title, content, labels))
            return "123", "https://www.blogger.com/blog/post/edit/1/123"

    monkeypatch.setattr(main, "research", lambda story, n: SOURCES)
    cfg = {"generation": {**CFG["generation"], "max_sources_per_article": 6, "max_labels": 6,
                          "on_unsupported_claims": "warn"},
           "topics": [{"name": "AI", "label": "الذكاء الاصطناعي"}]}
    story = {"topic": "AI", "headline": "OpenAI ships model", "members": [{"url": s["url"]} for s in SOURCES]}
    summary, blogger = [], FakeBlogger()
    assert main.process(story, cfg, FakeClaude(), store, blogger, [], False, summary)
    assert calls["write"] == 2 and blogger.posted[0][2][0] == "الذكاء الاصطناعي"
    assert "تنبيه" not in blogger.posted[0][1]  # rewrite fixed the claim, so no warning box
    assert store.known_urls([SOURCES[0]["url"]]) and store.recent_headlines() == ["OpenAI ships model"]
    assert "some-slug" in "\n".join(summary)
    # same story again is a duplicate by title
    assert not main.process(story, cfg, FakeClaude(), store, blogger, [draft().title], False, summary)
