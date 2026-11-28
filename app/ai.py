"""All Claude calls: article generation and claim verification."""
import logging

import anthropic
from pydantic import BaseModel

log = logging.getLogger(__name__)


class BudgetExceeded(Exception):
    pass


class GenerationFailed(Exception):
    pass


class Source(BaseModel):
    title: str
    publisher: str
    url: str
    published_at: str | None


class ArticleDraft(BaseModel):
    title: str
    permalink_slug: str
    search_description: str
    content_html: str
    labels: list[str]
    sources: list[Source]


class Verification(BaseModel):
    unsupported_claims: list[str]


class StoryGroups(BaseModel):
    same_story_groups: list[list[int]]
    already_covered: list[int]


GROUP_PROMPT = """You deduplicate news stories. You get numbered candidate headlines and a list of headlines already covered.
- same_story_groups: groups (2 or more candidate numbers) that report the same specific event or announcement. Different events about the same company are NOT the same story.
- already_covered: candidate numbers that report the same specific event as any already-covered headline.
Return empty lists when nothing matches."""


SYSTEM_PROMPT = """You are a senior Arabic technology journalist writing for a general Arab audience.

Write one original news-analysis article in formal Modern Standard Arabic (الفصحى), based only on the source texts the user provides.

Rules:
- Synthesize across sources. Never translate, or closely paraphrase, any single source paragraph by paragraph.
- Use only facts stated in the provided sources. Do not add numbers, dates, names or events from memory. Where sources disagree, say so.
- Do not use quotation marks for translated statements. Report what people said in indirect speech (e.g. وأوضح ... أن). Never invent a quote.
- Keep well-known product and company names in their original Latin spelling where that is common usage.
- Structure: a short introduction paragraph, then 3 to 6 sections each starting with <h2>, then a conclusion section.
- Allowed HTML tags only: h2, h3, p, ul, ol, li, blockquote, strong, em, a. No inline styles, no images, no scripts.
- Do NOT include a sources list in content_html; it is added automatically.

Fields:
- title: Arabic headline, specific and factual, no clickbait, max ~90 characters.
- permalink_slug: 3 to 6 lowercase English words joined by hyphens describing the story.
- search_description: Arabic summary for search engines, max 150 characters.
- labels: 2 to 5 short Arabic labels (topics, companies, technologies).
- sources: the sources you actually used, copied exactly (title, publisher, url, published_at) from the input. Only URLs from the input."""

VERIFY_PROMPT = """You check Arabic articles against their English source texts.
List every factual claim in the article (numbers, dates, names, events, attributions) that is NOT supported by the sources.
Ignore general background statements, opinions clearly framed as analysis, and wording/translation choices.
Write each unsupported claim briefly in Arabic. Return an empty list if everything is supported."""


def _sources_block(sources) -> str:
    return "\n\n".join(
        f"<source index=\"{i}\">\ntitle: {s['title']}\npublisher: {s['publisher']}\nurl: {s['url']}\n"
        f"published_at: {s['published_at']}\n\n{s['text']}\n</source>"
        for i, s in enumerate(sources, 1)
    )


class Claude:
    def __init__(self, cfg: dict, store):
        self.cfg = cfg["claude"]
        self.target_words = cfg["generation"]["target_word_count"]
        self.store = store
        self.client = anthropic.Anthropic()  # ANTHROPIC_API_KEY

    def _call(self, system, user, output_format):
        if self.store.tokens_today() >= self.cfg["daily_token_budget"]:
            raise BudgetExceeded(f"daily token budget {self.cfg['daily_token_budget']} reached")
        resp = self.client.beta.messages.parse(
            model=self.cfg["model"],
            max_tokens=self.cfg["max_output_tokens"],
            output_config={"effort": self.cfg["effort"]},
            # Server-side fallback: if the model declines for policy reasons, the server retries on its default fallback.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_format=output_format,
        )
        u = resp.usage
        self.store.add_usage(u.input_tokens + (u.cache_read_input_tokens or 0)
                             + (u.cache_creation_input_tokens or 0), u.output_tokens)
        if resp.stop_reason != "end_turn" or resp.parsed_output is None:
            raise GenerationFailed(f"stop_reason={resp.stop_reason}")
        return resp.parsed_output

    def write(self, topic: str, sources: list[dict], fix: list[str] | None = None) -> ArticleDraft:
        user = (f"Topic area: {topic}\nTarget length: about {self.target_words} Arabic words.\n\n"
                f"{_sources_block(sources)}")
        if fix:
            user += ("\n\nA previous draft had these problems (unsupported claims or failed checks). "
                     "Write the article again and fix all of them:\n- " + "\n- ".join(fix))
        return self._call(SYSTEM_PROMPT, user, ArticleDraft)

    def group(self, headlines: list[str], covered: list[str]) -> StoryGroups:
        user = ("Candidates:\n" + "\n".join(f"{i}. {h}" for i, h in enumerate(headlines))
                + "\n\nAlready covered:\n" + ("\n".join(f"- {h}" for h in covered) or "(none)"))
        return self._call(GROUP_PROMPT, user, StoryGroups)

    def verify(self, draft: ArticleDraft, sources: list[dict]) -> list[str]:
        user = f"<article>\n{draft.title}\n\n{draft.content_html}\n</article>\n\n{_sources_block(sources)}"
        return self._call(VERIFY_PROMPT, user, Verification).unsupported_claims
