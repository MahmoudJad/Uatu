# Arabic Content Engine (Blogger)

Every 6 hours: finds trending tech stories → researches ≥3 independent sources → Claude writes an original Modern Standard Arabic article → checks it → saves it as a **Blogger draft**. A human reviews and publishes.

## Pipeline

```
discover (Google News RSS signals, GDELT, your feeds)
 → cluster + rank → Claude groups same-story clusters & drops stories already covered
 → research (robots.txt respected, trafilatura text extraction, 1 source per domain)
 → Claude writes (structured output) → code checks (Arabic, length, sections, sources, quotes)
 → Claude verifies claims against sources → one rewrite if anything fails
 → sanitize HTML, append real source links → Blogger draft
 → state.db committed to the `state` branch; run summary on the Actions page
```

## Setup

1. **Blog:** Settings → Language → العربية; use an RTL-friendly theme; Settings → Meta tags → enable *Search description*. Copy the Blog ID from the dashboard URL (`blogID=...`).
2. **Google Cloud:** create a project → enable *Blogger API v3* → OAuth consent screen (External, scope `.../auth/blogger`) → **set publishing status to "In production"** (in Testing, refresh tokens die after 7 days) → Credentials → OAuth client ID → *Desktop app*.
3. **Refresh token (once, locally):**
   ```bash
   pip install google-auth-oauthlib
   GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=... python scripts/get_refresh_token.py
   ```
4. **Claude:** create an API key at platform.claude.com and set a monthly spend limit.
5. **GitHub:** push this folder to a repo (private recommended, since `state.db` lives in it). Add secrets: `ANTHROPIC_API_KEY`, `BLOGGER_BLOG_ID`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`.
6. **First runs:** Actions → *Arabic Content Engine* → Run workflow → `discover-only`, then `dry-run` (articles uploaded as an artifact, nothing posted), then `normal`.

## Local runs

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv -r requirements.txt
.venv/bin/python -m pytest -q
.venv/bin/python -m app.main --discover-only        # no AI, no posting
ANTHROPIC_API_KEY=... .venv/bin/python -m app.main --dry-run   # writes out/*.html
```

## Reviewing a draft

The run summary lists each draft with its edit link, a suggested **custom permalink** and **search description**. In Blogger: edit → Post settings → Permalink → Custom (paste) → Search description (paste) → publish. A red box at the top means the verifier found claims it couldn't match to sources; check them and delete the box.

## Tuning (`config/topics.yaml`)

Topics/keywords/labels, extra publisher feeds, drafts per run/day, target length, `on_unsupported_claims` (`warn` or `reject`), Claude model/effort and `daily_token_budget`.

Cost guide: about $0.40–0.50 per article on `claude-opus-5-5` (write + verify, more when a rewrite happens), plus about $0.03 per run for story grouping.
