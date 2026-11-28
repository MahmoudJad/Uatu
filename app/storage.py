import sqlite3
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles(
  id INTEGER PRIMARY KEY,
  title TEXT, headline TEXT, topic TEXT, status TEXT, blogger_post_id TEXT, edit_url TEXT,
  permalink_slug TEXT, error TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS article_sources(
  article_id INTEGER, url_norm TEXT, PRIMARY KEY(article_id, url_norm)
);
CREATE INDEX IF NOT EXISTS idx_article_sources_url ON article_sources(url_norm);
CREATE TABLE IF NOT EXISTS token_usage(
  day TEXT, tokens_in INTEGER, tokens_out INTEGER
);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, started_at TEXT DEFAULT CURRENT_TIMESTAMP,
  finished_at TEXT, outcome TEXT, detail TEXT
);
"""

TRACKING = ("utm_", "fbclid", "gclid", "mc_", "ref", "cmpid")


def normalize_url(url: str) -> str:
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(TRACKING)]
    host = p.netloc.lower().removeprefix("www.")
    return urlunsplit(("https", host, p.path.rstrip("/") or "/", urlencode(q), ""))


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class Store:
    def __init__(self, path="state.db"):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def start_run(self) -> int:
        cur = self.db.execute("INSERT INTO runs DEFAULT VALUES")
        self.db.commit()
        return cur.lastrowid

    def finish_run(self, run_id, outcome, detail=""):
        self.db.execute(
            "UPDATE runs SET finished_at=CURRENT_TIMESTAMP, outcome=?, detail=? WHERE id=?",
            (outcome, detail, run_id),
        )
        self.db.commit()

    def known_urls(self, urls) -> set[str]:
        norms = [normalize_url(u) for u in urls]
        if not norms:
            return set()
        q = f"SELECT url_norm FROM article_sources WHERE url_norm IN ({','.join('?' * len(norms))})"
        return {r[0] for r in self.db.execute(q, norms)}

    def recent_titles(self, limit=200) -> list[str]:
        q = "SELECT title FROM articles WHERE title IS NOT NULL ORDER BY id DESC LIMIT ?"
        return [r[0] for r in self.db.execute(q, (limit,))]

    def recent_headlines(self, limit=100) -> list[str]:
        q = "SELECT headline FROM articles WHERE headline IS NOT NULL ORDER BY id DESC LIMIT ?"
        return [r[0] for r in self.db.execute(q, (limit,))]

    def drafts_today(self) -> int:
        q = "SELECT COUNT(*) FROM articles WHERE status='draft' AND substr(created_at,1,10)=?"
        return self.db.execute(q, (today(),)).fetchone()[0]

    def tokens_today(self) -> int:
        q = "SELECT COALESCE(SUM(tokens_in+tokens_out),0) FROM token_usage WHERE day=?"
        return self.db.execute(q, (today(),)).fetchone()[0]

    def add_usage(self, tokens_in, tokens_out):
        self.db.execute("INSERT INTO token_usage VALUES (?,?,?)", (today(), tokens_in, tokens_out))
        self.db.commit()

    def record_article(self, *, title, topic, headline=None, status, source_urls, blogger_post_id=None,
                       edit_url=None, permalink_slug=None, error=None) -> int:
        # Sources are recorded for failures too, so a story that failed is not retried every run.
        cur = self.db.execute(
            "INSERT INTO articles(title, headline, topic, status, blogger_post_id, edit_url, permalink_slug, error)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (title, headline, topic, status, blogger_post_id, edit_url, permalink_slug, error),
        )
        self.db.executemany(
            "INSERT OR IGNORE INTO article_sources VALUES (?,?)",
            [(cur.lastrowid, normalize_url(u)) for u in source_urls],
        )
        self.db.commit()
        return cur.lastrowid
