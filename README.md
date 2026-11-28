# Uatu

is an AI-powered Content Intelligence Engine that monitors trending topics across the web, researches information from multiple sources, and transforms insights into original, SEO-optimized Arabic articles using Google Gemini. It automatically generates content in Modern Standard Arabic (فصحى) and publishes it as WordPress drafts for human review, powered by Python and GitHub Actions.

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

## Requirements

- Python 3.12+ and [uv](https://docs.astral.sh/uv/) (for local setup)
- A Blogger blog and a Google Cloud project
- A Claude API account at [platform.claude.com](https://platform.claude.com) with prepaid credits. A claude.ai chat subscription (free or paid) does **not** include API access.

## Setup

1. **Clone and install:**
   ```bash
   git clone https://github.com/MahmoudJad/Uatu.git && cd Uatu
   uv venv -p 3.12 .venv && uv pip install -p .venv -r requirements.txt
   cp .env.example .env   # fill in values as you go; no spaces after "="
   ```
2. **Blog:** Settings → Language → العربية; use an RTL-friendly theme; Settings → Meta tags → enable *Search description*. Copy the Blog ID from the dashboard URL (`blogID=...`) into `BLOGGER_BLOG_ID`.
3. **Google Cloud:** create a project → enable *Blogger API v3* → Google Auth Platform / OAuth consent screen (External, scope `.../auth/blogger`) → **Audience → Publish app ("In production")** (in Testing, refresh tokens die after 7 days) → Clients / Credentials → OAuth client ID → **Desktop app**. Copy the client ID and secret into `.env`.
4. **Refresh token (once, locally):**
   ```bash
   uv pip install -p .venv google-auth-oauthlib
   set -a; source .env; set +a
   .venv/bin/python scripts/get_refresh_token.py
   ```
   Sign in as the blog owner. Google shows "app not verified" for your own unpublished app: Advanced → Go to *(app name)*. Put the printed token into `GOOGLE_REFRESH_TOKEN`.
5. **Claude API key:** at [platform.claude.com/settings/keys](https://platform.claude.com/settings/keys) → Create Key (shown once, starts with `sk-ant-`). Add credits under Settings → Billing and set a monthly cap under Settings → Limits.
6. **GitHub secrets:** repo → Settings → Secrets and variables → Actions → add `ANTHROPIC_API_KEY`, `BLOGGER_BLOG_ID`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`.
7. **First runs:** Actions → *Arabic Content Engine* → Run workflow → `discover-only`, then `dry-run` (articles uploaded as an artifact, nothing posted), then `normal`. After that it runs every 6 hours.

## Local runs

```bash
set -a; source .env; set +a                     # the app reads env vars, not .env
.venv/bin/python -m pytest -q
.venv/bin/python -m app.main --discover-only    # no AI, no posting
.venv/bin/python -m app.main --dry-run          # writes out/*.html, posts nothing
```

## Troubleshooting

| Error | Fix |
|---|---|
| `zsh: command not found: pip` | Use `uv pip install -p .venv ...` as above. |
| `401 invalid_client` | Client ID/secret wrong or padded with spaces in `.env` / secrets, or the OAuth client isn't a *Desktop app*. |
| `403 access_denied` | App is in Testing and your account isn't a test user. Publish the app (step 3). |
| `invalid_grant` after a week | Token expired because the app was in Testing. Publish it, then rerun step 4. |

## Security and privacy

- `.env`, `state.db`, `out/` and `client_secret*.json` are git-ignored. Never commit them; secrets live only in GitHub Actions secrets.
- The workflow runs only on schedule or manual dispatch, so pull requests from forks can't read secrets.
- `state.db` is pushed to the `state` branch each run. It holds no keys, but in a **public** repo anyone can see article titles, Blogger post IDs, draft edit links, run errors and token usage. Dry-run artifacts are also downloadable. Use a private repo if that matters to you.

## Reviewing a draft

The run summary lists each draft with its edit link, a suggested **custom permalink** and **search description**. In Blogger: edit → Post settings → Permalink → Custom (paste) → Search description (paste) → publish. A red box at the top means the verifier found claims it couldn't match to sources; check them and delete the box.

## Tuning (`config/topics.yaml`)

Topics/keywords/labels, extra publisher feeds, drafts per run/day, target length, `on_unsupported_claims` (`warn` or `reject`), Claude model/effort and `daily_token_budget`.

Cost guide: about $0.40–0.50 per article on `claude-opus-5-5` (write + verify, more when a rewrite happens), plus about $0.03 per run for story grouping.

## License

Not Allowed for anyone to reuse it without permission from [Mahmoud ElGaml](https://www.facebook.com/MahmoudElg4ml)
