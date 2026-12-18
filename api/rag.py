"""
RAG engine: receives a query, retrieves the relevant chunks from the vector store
and generates an answer through an LLM (Ollama or Claude API).

Retrieval pipeline:
  1. Query expansion — synonyms and variants for municipal queries
  2. Hybrid search — cosine similarity + BM25 with RRF
  3. Re-ranking — title boost + duplicate penalty
"""

import asyncio
import logging
import re
import sys
import threading
from collections.abc import AsyncGenerator
from datetime import timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

from api import linkcheck, maintenance, openai_llm, shadow, smalltalk, typos
from api.filelock import file_lock
from api.knownfacts import fact_date, is_expired
from api.safefile import dump_line, read_json_bounded, write_text_atomic
from config.settings import (
    ANTHROPIC_API_KEY,
    ATTACHMENT_PASSAGES,
    BEDROCK_AWS_REGION,
    BEDROCK_MODEL,
    BEDROCK_REWRITE_MODEL,
    CLAUDE_MAX_TOKENS,
    CLAUDE_MODEL,
    CLAUDE_REWRITE_MODEL,
    CRAWL_ALLOWED_DOMAINS,
    KNOWN_FACTS_DYNAMIC_FILE,
    LLM_EFFORT,
    LLM_PROVIDER,
    OLLAMA_BASE_URL,
    OLLAMA_CHAT_TIMEOUT,
    OLLAMA_MODEL,
    OPENAI_MAX_TOKENS,
    OPENAI_MODEL,
    OPENAI_PRICE_IN,
    OPENAI_PRICE_OUT,
    OPENAI_REWRITE_MODEL,
    QUERY_REWRITE,
    RETENTION_STATS_DAYS,
    RETRIEVAL_TOP_K,
    SITE_URL,
    SYSTEM_PROMPT_EN,
    SYSTEM_PROMPT_IT,
    WEATHER_ALERTS,
    is_migrated_source,
    now_local,
)
from indexer.embedder import embed_query
from indexer.textclean import strip_invisible_chars
from indexer.vector_store import (
    act_labels,
    article_passages,
    attachment_passages,
    document_passages,
    find_acts,
    find_grants,
    hybrid_search,
    index_knows,
    is_act_label,
    latest_news,
    latest_version_passages,
    name_passages,
    news_followups,
    sources_of_links,
    url_key,
    version_info,
    whole_documents,
)

log = logging.getLogger(__name__)

# Claude models: direct Anthropic API ("claude") or AWS Bedrock ("bedrock")
_USES_CLAUDE = LLM_PROVIDER in ("claude", "bedrock")
# A model behind an OpenAI-compatible API (api/openai_llm.py)
_USES_OPENAI = LLM_PROVIDER == "openai"
_ANSWER_MODEL = BEDROCK_MODEL if LLM_PROVIDER == "bedrock" else CLAUDE_MODEL
_REWRITE_MODEL = BEDROCK_REWRITE_MODEL if LLM_PROVIDER == "bedrock" else CLAUDE_REWRITE_MODEL
_claude_client_instance = None

# Models that reject temperature (400) and control reasoning with
# output_config.effort; reasoning counts toward max_tokens, so headroom is needed.
_EFFORT_MODELS = ("claude-sonnet-5", "claude-opus-5", "claude-opus-4-7", "claude-opus-4-8", "claude-fable")
_THINKING_MARGIN = 3072
_REFUSAL_TEXT = ("Non posso rispondere a questa richiesta. Per informazioni puoi rivolgerti "
                 "agli uffici comunali.")


def _model_options(model: str, temperature: float, max_tokens: int) -> dict:
    """Request parameters that depend on the model. temperature goes in
    extra_body because anthropic 1.x removed it from the signature (also works with 0.x)."""
    base = model.split("anthropic.", 1)[1] if "anthropic." in model else model
    if base.startswith(_EFFORT_MODELS):
        return {"max_tokens": max_tokens + _THINKING_MARGIN,
                "extra_body": {"output_config": {"effort": LLM_EFFORT}}}
    return {"max_tokens": max_tokens, "extra_body": {"temperature": temperature}}


def _text_of(message) -> str:
    """Answer text: reasoning blocks (even empty ones) may precede the text."""
    return "".join(b.text for b in message.content if getattr(b, "type", "") == "text").strip()


def _claude_client():
    """Async client for the Claude models, created once per process."""
    global _claude_client_instance
    if _claude_client_instance is None:
        import anthropic
        if LLM_PROVIDER == "bedrock":
            _claude_client_instance = anthropic.AsyncAnthropicBedrock(aws_region=BEDROCK_AWS_REGION)
        else:
            _claude_client_instance = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY)
    return _claude_client_instance

# Thresholds and weights depend on the embedding model: tuned for bge-m3 on 04/10/2026
# on 100 questions with a correct page and 12 off-topic ones (with mxbai-embed-large they were
# 0.38 / 0.55 / weights 0.4-0.6, but mxbai gave ~0.70 even to off-topic questions).
# bge-m3 cosine of the best passage: on-topic questions 0.56-0.70, off-topic 0.38-0.50,
# random passages ~0.35.
# Check on the full index (05/10/2026, 222,480 passages): correct page within the 7
# passages 80/100 (mxbai 58); best off-topic passage p50 0.49 / p90 0.53, so
# 0.45 let through 5.5 off-topic passages out of 7 and 0.50 lets through 1.9 (80 → 79 on-topic).

# Minimum similarity threshold to include a chunk in the context
MIN_SIMILARITY = 0.50

# Retrieval "confidence" threshold: if even the best chunk stays below
# this cosine similarity value, the answer is probably built on
# documents that are only thematically close (e.g. budgets for a service question)
# and not really relevant. It is used to log these cases in gaps.jsonl for
# review — it does not alter the answer.
RETRIEVAL_CONFIDENCE = 0.52

# RRF fusion weights between vector search and BM25 (sum 1)
VECTOR_WEIGHT = 0.6
BM25_WEIGHT = 0.4

# PDF passage penalty in re-ranking: at similar relevance the site
# pages, written for citizens, come first; the PDF stays among the 7 if it is really more
# relevant (forms, regulations). On a reference index, where PDFs are most of the
# passages (attachments of the pages: forms but also theses, plans, drawings), this
# raised the rank of the correct page without losing any test question. Manually
# loaded TXT and DOCX files (inbox) are "document" and are not penalised; inbox PDFs are
# "pdf" like any other and are.
PDF_PENALTY = 0.04

# News passages (site news, bulletin articles and their attachments) are many and lexically
# close to the service pages they announce: at similar relevance the service page comes first.
# Tuned on 22/10/2026 over 100 questions with a known page: 0.04 lifted the right page into the
# first three for 3 more questions (72 -> 75) and cut the news/noise passages among the 7 from
# 1.8 to 1.4 per question, while 10 news questions kept the same news on top; 0.06 cost two of
# them the first place. News stays among the 7 when it is really what is asked.
NEWS_PENALTY = 0.04
# Passages from retired domains (MIGRATED_DOMAINS) have no working link: at similar relevance a
# page the user can open comes first (+1 question with the right page among the 7 in the same test).
MIGRATED_PENALTY = 0.03
# A transparency document published year after year («Compensi degli amministratori anno 2022» …
# «anno 2025»): at similar relevance the latest version comes first, by this much for every year of
# distance (up to three), unless the question names the year of the older one.
OLD_VERSION_PENALTY = 0.02
# Passages added after the search: of the documents whose first passage (the heading with the list of
# attachments) was chosen, the passage closest to the question (the figure is in the attachment).
DOCUMENT_PASSAGES = 2
# A question that carries the link of a document of the index («posso partecipare a questo bando?
# https://…») is about that document: it is given to the model whole, as one passage, when it is
# within this many characters (shared among the documents, at most LINKED_DOCUMENTS of them); of a
# longer one, the first passage and the passages closest to the question that fit. On the reference
# index (26/11/2026) 97% of the documents are within 16,000 characters, but the median call for a
# job is 38,000, and the one that showed the problem 17,800.
LINKED_DOCUMENT_CHARS = 40000
LINKED_DOCUMENTS = 2
# Of an act named by number, the passages the search found in it (the minutes of the session where
# the question's subject is discussed) that are added after the RETRIEVAL_TOP_K places.
ACT_SEARCH_PASSAGES = 2
# A name the question writes with capitals («Giorgio Vanni», «Max Gazzè»): the passages that contain
# it word for word, at most this many, are added after the RETRIEVAL_TOP_K places, whatever their
# semantic score; only when at most NAME_MAX_DOCUMENTS documents contain it.
NAME_PASSAGES = 3
NAME_MAX_DOCUMENTS = 30
# «C'è un incontro più recente?», «qual è l'ultima allerta?», «novità sulla DMO?»: the newest news items
# of the topic of the question, at most this many, are added after the RETRIEVAL_TOP_K places (see
# indexer.vector_store.latest_news): the search finds the items that look like the question, not the
# newest. Only for the questions that ask for the most recent thing (_RECENT_RE).
LATEST_NEWS_PASSAGES = 2
# «Prima mi hai detto che l'incontro più recente era a ottobre… cambi idea o menti?» (14/12/2026): the
# page an earlier answer of the conversation cited (the news item of the meeting of 16 October 2026)
# was not found again by the search for the new question, and the model took back as «not on the site»
# what it had read there. The pages the previous answers link, at most CITED_DOCUMENTS of them, the
# latest answer first, are given again after the places: their beginning and the parts closest to the
# question, within CITED_DOCUMENT_CHARS (shared).
CITED_DOCUMENTS = 2
CITED_DOCUMENT_CHARS = 3000
_RECENT_RE = re.compile(
    r"\brecent\w*|\bultim[oaie]\b|\bnovit[aà]\b|\baggiornament\w*|\ba che punto\b|\bsviluppi\b"
    r"|\blatest\b|\bnewest\b|\blast\b|\bupdates?\b|\bnews\b",
    re.IGNORECASE)
_NAME_RE = re.compile(r"\b[A-ZÀ-Ý][a-zà-ÿ'’]+(?:\s+[A-ZÀ-Ý][a-zà-ÿ'’]+){1,3}\b")

# Keyword → competent office map — loaded from config/offices.json
def _load_office_map() -> list[tuple[re.Pattern, str, str, list[re.Pattern]]]:
    import json as _j
    f = Path(__file__).parent.parent / "config" / "offices.json"
    if not f.exists():
        return []
    try:
        entries = _j.loads(f.read_text(encoding="utf-8"))
        result = []
        for e in entries:
            url = SITE_URL.rstrip("/") + e["path"] if e.get("path") else e.get("url", "")
            # Whole words, as for known facts: before, "cie" matched inside
            # "società" or "specie" and "imposta" inside "impostazioni".
            pattern = re.compile(r"\b(?:" + "|".join(re.escape(k.lower()) for k in e["keywords"]) + r")\b")
            # Phrases removed from the question before matching this office, as for known facts:
            # "palme" is meant for the trees, not for a place called "Cinema delle Palme".
            ignore = [re.compile(r"\b" + r"\s+".join(map(re.escape, p.lower().split())) + r"\b")
                      for p in e.get("ignore_phrases", []) if p.strip()]
            result.append((pattern, e["name"], url, ignore))
        return result
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning(f"Could not load offices.json: {exc}")
        return []

_OFFICE_MAP = _load_office_map()


def suggest_office(query: str) -> str | None:
    """Suggests the competent office based on the query keywords."""
    query_lower = query.lower()
    for pattern, office_name, office_url, ignore in _OFFICE_MAP:
        text = query_lower
        for phrase in ignore:
            text = phrase.sub(" ", text)
        if pattern.search(text):
            return f"Per questo argomento puoi contattare: **{office_name}** — {office_url}"
    return None

# Synonyms for query expansion — loaded from config/synonyms.json.
# The file is specific to the domain of the organisation using the system.
# If the file does not exist, no expansion is applied.
def _load_synonyms() -> dict[str, list[str] | dict[str, list[str]]]:
    import json as _j
    f = Path(__file__).parent.parent / "config" / "synonyms.json"
    if not f.exists():
        return {}
    try:
        return _j.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning(f"Could not load synonyms.json: {exc}")
        return {}

_SYNONYMS = _load_synonyms()


def _synonym_words(query: str, acronyms: bool) -> list[str]:
    """The words the synonym keys found in the question add: the acronyms («CI», a key with a capital
    letter) or the other keys."""
    query_lower = query.lower()
    words = []
    for term, entry in _SYNONYMS.items():
        # An entry is the list of words to add, or {"add": [...], "unless": [...]}: the words are not
        # added when one of the "unless" words starts a word of the question. «aperto» adds the words
        # of the opening hours, which pushed the news of a «Consiglio comunale aperto» out of the search
        if isinstance(entry, dict):
            synonyms, unless = entry.get("add") or [], entry.get("unless") or []
        else:
            synonyms, unless = entry, []
        if not isinstance(synonyms, list) or not isinstance(unless, list):
            continue
        if (term != term.lower()) != acronyms:
            continue
        if acronyms:
            # An acronym matches only written as in the key and as a whole word: «CI» is the identity
            # card, «ci» the pronoun («ci sono», «cosa ci serve»), «CIIP» another word
            if not re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", query):
                continue
        # A term is the start of a word ("nubend" for "nubendi"), never its middle: "cie" inside
        # "autosufficienti" added the identity card, "rata" inside "deliberata" the TARI instalments
        elif not re.search(r"\b" + re.escape(term), query_lower):
            continue
        if any(re.search(r"\b" + re.escape(str(word).lower()), query_lower) for word in unless):
            continue
        words.extend(str(s) for s in synonyms)
    return words


def acronym_words(query: str) -> list[str]:
    """The words of the acronyms in the question («CI» → «carta d'identità»): they count for the known
    facts too, so «il rinnovo della CI» brings the fact on the identity card as «carta d'identità» does."""
    return _synonym_words(query, acronyms=True)


def expand_query(query: str) -> str:
    """
    Expands the query with municipal-domain synonyms.
    Returns the original query + related terms.
    """
    expansions = acronym_words(query) + _synonym_words(query, acronyms=False)
    if expansions:
        return query + " " + " ".join(expansions)
    return query


def rerank(chunks: list[dict], query: str) -> list[dict]:
    """
    Lightweight re-ranking without an additional model:
    - Boost if query terms appear in the title
    - Boost if the category is "servizio" (more useful to the user)
    - Penalty for PDF passages (PDF_PENALTY), news passages (NEWS_PENALTY), passages from
      retired domains (MIGRATED_PENALTY) and older yearly versions of a document (OLD_VERSION_PENALTY)
    - Penalty for duplicate chunks (same source + similar text)
    """
    query_terms = set(re.findall(r"\w+", query.lower()))
    query_years = set(re.findall(r"\b20[0-4]\d\b", query))

    seen_sources: dict[str, int] = {}
    scored = []

    for chunk in chunks:
        score = chunk["score"]

        # Title boost
        title_terms = set(re.findall(r"\w+", chunk.get("title", "").lower()))
        title_overlap = len(query_terms & title_terms)
        score += title_overlap * 0.02

        # Service category boost
        if chunk.get("category") == "servizio":
            score += 0.01

        if chunk.get("doc_type") == "pdf":
            score -= PDF_PENALTY
        if chunk.get("category") in ("notizia", "allegato"):   # news item, or an attachment of one
            score -= NEWS_PENALTY
        if is_migrated_source(chunk.get("source", "")):
            score -= MIGRATED_PENALTY
        version = version_info(chunk.get("source", ""))
        if version and version[0] < version[1] and str(version[0]) not in query_years:
            score -= OLD_VERSION_PENALTY * min(3, version[1] - version[0])

        # Same-source duplicate penalty
        src = chunk.get("source", "")
        if src in seen_sources:
            score -= 0.05 * seen_sources[src]
        seen_sources[src] = seen_sources.get(src, 0) + 1

        scored.append((score, chunk))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [c for _, c in scored]


# Known facts always available, independent of retrieval.
# Useful for basic information that the embedding does not retrieve well
# (addresses, opening hours, institutional contacts). Loaded from config/known_facts.json.
def _parse_known_facts(entries: list[dict], written_by_admin: bool = False) -> list[dict]:
    """written_by_admin: the facts of config/known_facts.json, whose addresses may become links
    (see link_hosts()); not those of the dynamic file, which a job builds from pages it reads."""
    result = []
    for e in entries:
        if not isinstance(e, dict):
            continue   # a malformed entry (the dynamic file is written by another account): skipped
        # Explicit precedence: "source" (full URL) takes priority; otherwise
        # "source_path" relative to SITE_URL; otherwise no source.
        # (It used to be a single expression with wrong precedence: facts with
        #  only "source" ended up with an empty URL.)
        if e.get("source"):
            source = e["source"]
        elif e.get("source_path"):
            source = SITE_URL.rstrip("/") + e["source_path"]
        else:
            source = ""
        try:
            expires = fact_date(e, "expires")
        except ValueError as exc:
            # a mistyped date must not switch a fact off: it stays in use, and the daily report lists it
            log.warning("Known fact «%s»: %s; used as if it had no end date", str(e.get("title", ""))[:80], exc)
            expires = None
        result.append({
            "keywords":    set(e["keywords"]),
            "expires":     expires,   # the last day the fact is used (api/knownfacts.py); None = no end
            "require_any": set(e.get("require_any", e["keywords"])),
            # Phrases removed from the question before matching this fact: "storico" is meant for
            # "stato di famiglia storico", not for "centro storico".
            "ignore":      [re.compile(r"\b" + r"\s+".join(map(re.escape, p.lower().split())) + r"\b")
                            for p in e.get("ignore_phrases", []) if p.strip()],
            "chunk": {
                # characters a reader cannot see but a model reads, as in every indexed passage
                "text":     strip_invisible_chars(str(e["text"])),
                "title":    strip_invisible_chars(str(e["title"])),
                "source":   source,
                "score":    1.0,
                "category": e.get("category", "pagina"),
                "known":    True,
                "admin":    written_by_admin,
                # the job that wrote the fact has just read every page it links: not tried again
                "links_checked": e.get("links_checked") is True,
            },
        })
    return result


def _load_known_facts() -> list[dict]:
    import json as _j
    f = Path(__file__).parent.parent / "config" / "known_facts.json"
    if not f.exists():
        return []
    try:
        return _parse_known_facts(_j.loads(f.read_text(encoding="utf-8")), written_by_admin=True)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning(f"Could not load known_facts.json: {exc}")
        return []

_KNOWN_FACTS = _load_known_facts()

# Facts written by a job (scripts/council_sessions.py): the file is checked at most once
# a minute and reread when it changes, so the API never needs a restart for them.
_DYNAMIC_FACTS: dict = {"facts": [], "mtime": None, "checked": 0.0}
_DYNAMIC_CHECK_SECONDS = 60
# The file is written by the sync account, not by this one: it is read without following a link,
# refused if it is not a regular file (a FIFO would block the retrieval thread) or bigger than this.
_DYNAMIC_FACTS_MAX_BYTES = 4 * 1024 * 1024


def _dynamic_known_facts() -> list[dict]:
    import time as _t
    now = _t.monotonic()
    if now - _DYNAMIC_FACTS["checked"] < _DYNAMIC_CHECK_SECONDS:
        return _DYNAMIC_FACTS["facts"]
    _DYNAMIC_FACTS["checked"] = now
    try:
        mtime = KNOWN_FACTS_DYNAMIC_FILE.lstat().st_mtime
    except OSError:
        mtime = None
    if mtime != _DYNAMIC_FACTS["mtime"]:
        facts: list[dict] = []
        if mtime is not None:
            try:
                facts = _parse_known_facts(read_json_bounded(
                    KNOWN_FACTS_DYNAMIC_FILE, _DYNAMIC_FACTS_MAX_BYTES, list))
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                log.warning(f"Could not load {KNOWN_FACTS_DYNAMIC_FILE.name}: {exc}")
        _DYNAMIC_FACTS["facts"] = facts
        _DYNAMIC_FACTS["mtime"] = mtime
        log.info("Dynamic known facts loaded: %d", len(facts))
    return _DYNAMIC_FACTS["facts"]


def _inject_known_facts(query: str) -> list[dict]:
    """Returns the known facts relevant to the query (static ones first, then the dynamic ones)."""
    lowered = " ".join([query, *acronym_words(query)]).lower()
    words = set(re.findall(r"\w+", lowered))
    today = now_local().date()   # read at every question: a fact ends at midnight without a restart
    results = []
    for fact in _KNOWN_FACTS + _dynamic_known_facts():
        if is_expired(fact["expires"], today):
            continue
        keywords = fact["keywords"]
        require_any = fact.get("require_any", keywords)
        q = words
        if fact.get("ignore"):
            text = lowered
            for pattern in fact["ignore"]:
                text = pattern.sub(" ", text)
            q = set(re.findall(r"\w+", text))
        if q & keywords and q & require_any:
            results.append(fact["chunk"])
    return results


# «cosa dice la determina n. 1200 del 2025?», «delibera di giunta 45/2024», «ordinanza numero 1171
# del 2026»: the kind of act, its number and its year. A number without a year is not enough (each
# year starts again from 1).
_ACT_QUERY_RE = re.compile(
    r"\b(determin\w*|deliber\w*|ordinanz\w*|decret\w*|atto|atti|provvediment\w*)\b"
    r"[^\d\n]{0,60}?"
    r"(?:\bn\.?|n°|\bnum\.?|\bnumero)?\s*(\d{1,6})\s*(?:/|-|\bdel\b|\bdell'anno\b|\banno\b)\s*"
    r"(?:\d{1,2}[/.-]\d{1,2}[/.-])?(\d{4})\b", re.IGNORECASE)   # «n. 36 del 2026», «n. 36 del 13/06/2026»
_ACT_QUERY_KINDS = {"determin": "determina", "deliber": "delibera", "ordinanz": "ordinanza",
                    "decret": "decreto"}
_ACT_DATE_RE = re.compile(r"\bData: (\d\d/\d\d/\d{4})\b")
_ACT_TITLE_DATE_RE = re.compile(r"\bdel (\d\d/\d\d/\d{4})\b")


def parse_act_query(query: str) -> tuple[str, int, int] | None:
    """(kind, number, year) asked for in the question, or None. kind is «determina», «delibera»,
    «ordinanza», «decreto» or '' («atto n. 12 del 2025»: any kind)."""
    m = _ACT_QUERY_RE.search(query)
    if not m:
        return None
    number, year = int(m[2]), int(m[3])
    if not 1990 <= year <= now_local().year + 1:
        return None
    word = m[1].lower()
    kind = next((k for stem, k in _ACT_QUERY_KINDS.items() if word.startswith(stem)), "")
    return kind, number, year


# «cosa dice l'articolo 18 del regolamento?», «art. 5»: the article asked for, if any
_ARTICLE_QUERY_RE = re.compile(r"\bart(?:icolo|\.)\s*(\d{1,3})(?![\d.,])", re.IGNORECASE)


def parse_article_query(query: str) -> int | None:
    m = _ARTICLE_QUERY_RE.search(query)
    return int(m[1]) if m else None


def _act_date(chunk: dict) -> str:
    m = _ACT_DATE_RE.search(chunk.get("text", "")[:800]) or _ACT_TITLE_DATE_RE.search(chunk.get("title", ""))
    return m[1] if m else ""


def _acts_by_number(query: str) -> list[dict]:
    """The acts the question names by number and year, looked up in the index (not searched: a
    number is not a word). «di giunta» or «di consiglio» keeps the resolutions of that body, and the
    cards of the transparency section (which do not name the body) with the same date."""
    parsed = parse_act_query(query)
    if parsed is None:
        return []
    kind, number, year = parsed
    found = find_acts(number, year, kind)
    lowered = query.lower()
    body = next((b for b in ("giunta", "consiglio") if b in lowered), "")
    if body and found:
        named = [c for c in found if body in c.get("title", "").lower()]
        if named:
            dates = {_act_date(c) for c in named}
            found = named + [c for c in found if c not in named and _act_date(c) in dates]
    for c in found:
        c["known"] = True   # shown among the sources even when the answer does not cite the link
    if found:
        log.info(f"Act by number: {kind or 'atto'} {number}/{year}: {len(found)} passages")
    return found


# The passages of the acts job (the registers of the resolutions read from the notice board) have no
# link of their own: their address is the search page of the register, with a fragment that only
# tells the acts apart («?page_id=808#atto-2026-35»). Given as it is, that address opens the search
# page and nothing else. The same resolution has, since 2023, a card in the transparency section
# with a page of its own and the attachments.
_ACT_SOURCE_RE = re.compile(r"#atto-(\d{4})-(\d{1,6})$")
# the lines of the «latest acts» fact of the same job: «- n. 36 del 13/06/2026: ELEZIONE DEL …»
_LATEST_ACT_LINE_RE = re.compile(r"^- n\. (\d{1,6}) del (\d\d/\d\d/\d{4}):", re.MULTILINE)
_MONTHS = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
           "settembre", "ottobre", "novembre", "dicembre")
_DATE_WORDS_RE = re.compile(r"\b(\d{1,2})°?\s+(" + "|".join(_MONTHS) + r")\s+(\d{4})\b", re.IGNORECASE)
_DATE_DIGITS_RE = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b")
LATEST_ACT_CARDS = 8   # at most, from the «latest acts» fact


def _query_dates(query: str) -> set[str]:
    """The dates the question names, as dd/mm/yyyy («13 giugno 2026», «13/06/2026»)."""
    dates = {f"{int(d):02d}/{int(m):02d}/{y}" for d, m, y in _DATE_DIGITS_RE.findall(query)}
    for d, month, y in _DATE_WORDS_RE.findall(query):
        dates.add(f"{int(d):02d}/{_MONTHS.index(month.lower()) + 1:02d}/{y}")
    return dates


def _listed_acts(chunk: dict, query: str) -> list[tuple[int, int, str]]:
    """(number, year, date) of the acts listed in a «latest acts» passage that the question points
    at: those of a date it names, or those whose number it names along with the year."""
    lines = _LATEST_ACT_LINE_RE.findall(chunk.get("text", ""))
    if not lines:
        return []
    dates = _query_dates(query)
    years = set(re.findall(r"\b(20[0-4]\d)\b", query))
    numbers = {int(n) for n in re.findall(r"\b(\d{1,4})\b", query)} - {int(y) for y in years}
    out = []
    for number, date in lines:
        year = date[-4:]
        if date in dates or (int(number) in numbers and year in years):
            out.append((int(number), int(year), date))
    return out[:LATEST_ACT_CARDS]


def _with_act_cards(chunks: list[dict], query: str = "") -> list[dict]:
    """The transparency card of every resolution of the acts job among the chunks (same number,
    year and date), put right after its passage as a known fact, so that the answer can give the
    link that opens the act instead of the search page. The acts of the «latest acts» fact that the
    question points at (by date, or by number and year) get their card too."""
    out, seen = [], {c.get("source", "") for c in chunks}

    def attach(number: int, year: int, date: str) -> None:
        for row in find_acts(number, year, "delibera"):
            src = row.get("source", "")
            if src in seen or _ACT_SOURCE_RE.search(src) or not date or _act_date(row) != date:
                continue
            row["known"] = True
            seen.add(src)
            out.append(row)

    for c in chunks:
        out.append(c)
        m = _ACT_SOURCE_RE.search(c.get("source", ""))
        if m:
            attach(int(m[2]), int(m[1]), _act_date(c))
            continue
        for number, year, date in _listed_acts(c, query):
            attach(number, year, date)
    if len(out) > len(chunks):
        log.info("Act cards: %d attached", len(out) - len(chunks))
    return out


def _with_followups(chunks: list[dict]) -> list[dict]:
    """The later news item that ends what a news item among the chunks announced (a ban revoked, a
    road reopened), put right after it: without it the answer gives a ban of months before as
    possibly still in force."""
    try:
        found = news_followups(chunks)
    except (ValueError, OSError) as e:
        log.warning(f"News follow-ups skipped: {e}")
        return chunks
    if not found:
        return chunks
    out = []
    for c in chunks:
        out.append(c)
        if c.get("source", "") in found:
            out.append(found[c["source"]])
    log.info("News follow-ups: %d attached", len(found))
    return out


# «Quali contributi ha ricevuto la Croce Rossa dal Comune nel 2025?»: a question about money given to
# someone named. The cards of the grants section are looked up by the beneficiary's name.
_GRANT_QUERY_RE = re.compile(
    r"\b(contribut\w*|sovvenzion\w*|finanziament\w*|finanziat\w*|sussid\w*|erogat\w*|erogazion\w*|concess\w*|"
    r"vantagg\w*|patrocin\w*|liquidat\w*|liquidazion\w*|soldi|fondi|ricevut\w*|affidament\w*|affidat\w*|"
    r"pagat\w*|incaric\w*|versat\w*|versament\w*|dato|dati|dare|elargit\w*|riconosciut\w*|spes[aeio])\b", re.IGNORECASE)
GRANT_CARDS = 4   # cards of the beneficiary put before the search results (the most recent)


def _grants_by_beneficiary(query: str) -> list[dict]:
    """The grant cards of the beneficiary the question names, with a summary of all its cards (how
    many, which years, the sum of the amounts), put before the search results as known facts are.
    Unlike known facts they are listed under the answer only when it cites them."""
    if not _GRANT_QUERY_RE.search(query):
        return []
    words = set(re.findall(r"[a-zà-ü]{3,}", query.lower()))
    years = re.findall(r"\b20[0-4]\d\b", query)
    cards, info = find_grants(words, int(years[0]) if years else None, limit=GRANT_CARDS)
    if not cards:
        return []
    section = re.sub(r"&dettaglio=\d+.*$", "", cards[0].get("source", ""))
    names = ", ".join(info["beneficiaries"])
    when = f"nell'anno {info['year']}" if info.get("year") else (
        f"dal {info['years'][0]} al {info['years'][1]}" if info["years"][0] != info["years"][1] else f"nel {info['years'][0]}")
    total = f"{info['total']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    text = (f"Atti di concessione pubblicati nella sezione «Sovvenzioni, contributi, sussidi, vantaggi economici» "
            f"dell'Amministrazione Trasparente a favore di {names}: {info['count']} schede {when}, per un importo "
            f"complessivo di {total} € (somma degli importi delle {info['with_amount']} schede che lo indicano: "
            f"contributi, rimborsi, corrispettivi e liquidazioni insieme). Qui sotto le {len(cards)} schede più recenti, "
            f"ognuna con l'importo, l'atto e il link; l'elenco completo, con la ricerca per beneficiario, è nella pagina "
            f"della sezione: {section}")
    summary = {"text": text, "title": f"Contributi e pagamenti del Comune a {names} (dalle schede della Trasparenza)",
               "source": section, "score": 1.0, "category": "documento", "admin": False}
    # Not "known": the cards are found by a word of the question, so under an answer that cites no
    # source (shown_sources) they would be listed although the question was about something else
    log.info(f"Grants by beneficiary: {names}: {info['count']} cards, {len(cards)} shown")
    return [summary, *cards]


_URL_RE = re.compile(r"https?://[^\s)\]>\"'*<]+", re.IGNORECASE)
_LINKED_NOTE = "(Documento della pagina indicata con un link nella domanda{partial}.)\n"
_LINKED_PARTIAL = ": è lungo, qui ci sono l'inizio e le parti più vicine alla domanda, «[…]» segna quelle omesse"
_CITED_NOTE = "(Pagina indicata con un link in una tua risposta precedente di questa conversazione{partial}.)\n"
_CITED_PARTIAL = ": qui ci sono l'inizio e le parti più vicine alla domanda, «[…]» segna quelle omesse"


def cited_links(history: list[dict] | None) -> list[str]:
    """The links written in the previous answers of the conversation, the latest answer first."""
    urls: list[str] = []
    for m in reversed(history or []):
        if m.get("role") == "assistant":
            urls += [u.rstrip(".,;:!?") for u in _URL_RE.findall(str(m.get("content", "")))]
    return list(dict.fromkeys(urls))


def _cited_documents(urls: list[str], query_vec: list[float] | None, chosen: list[dict]) -> list[dict]:
    """The documents of the index that the previous answers linked and the chosen passages do not
    already give (see CITED_DOCUMENTS), with a note that says where they come from."""
    found = sources_of_links(urls)
    have = {c.get("source", "") for c in chosen}
    sources = [s for s in dict.fromkeys(found[u] for u in urls if u in found) if s not in have]
    if not sources:
        return []
    docs = whole_documents(sources[:CITED_DOCUMENTS], query_vec, CITED_DOCUMENT_CHARS)
    for d in docs:
        d["text"] = _CITED_NOTE.format(partial=_CITED_PARTIAL if d.pop("partial") else "") + d["text"]
    if docs:
        log.info(f"Cited documents: {len(docs)} from {', '.join(d['source'][-60:] for d in docs)}")
    return docs


def _linked_sources(query: str) -> tuple[str, list[str]]:
    """The links of the question that are documents of the index: (the question without them, the
    addresses of those documents as indexed). A link is looked up, never fetched: one that is not in
    the index stays in the question as it was. The question without the links is '' when nothing
    else was written."""
    urls = list(dict.fromkeys(u.rstrip(".,;:!?") for u in _URL_RE.findall(query)))
    found = sources_of_links(urls) if urls else {}
    if not found:
        return query, []
    asked = query
    for url in sorted(found, key=len, reverse=True):
        asked = asked.replace(url, " ")
    asked = re.sub(r"\s+", " ", asked).strip()
    sources = list(dict.fromkeys(found.values()))[:LINKED_DOCUMENTS]
    return (asked if re.search(r"[a-zà-ü]{2,}", asked, re.IGNORECASE) else ""), sources


# «Dammi il testo completo della delibera n. 121 del 2026», «di cosa parla la determina n. 1200?»: the
# act named by number is given from its beginning, not by its first passage only. That passage names
# the act and lists its attachments; with it alone the model answered that it had only the
# certificate of publication of a resolution whose minutes are 357 passages long (29/11/2026).
_ACT_TEXT_RE = re.compile(
    r"\btest[oi]\b|\bintegrale\b|\bper intero\b|\briassun|\bsintesi\b|\bdi cosa (?:parla|tratta)"
    r"|\bcosa (?:dice|prevede|stabilisce|dispone|decide)\b|\bcontenut[oi]\b"
    r"|\b(?:full|whole) text\b|\bsummar|\bwhat (?:does|do) .{0,40}\b(?:say|provide|decide)\b",
    re.IGNORECASE)
_ACT_TEXT_NOTE = "(Testo dell'atto chiesto nella domanda{partial}.)\n"
_ACT_TEXT_PARTIAL = (": è lungo, qui c'è solo la parte iniziale, «[…]» segna ciò che manca; il testo intero, "
                     "con gli allegati, è nella pagina dell'atto")


def _with_act_texts(known: list[dict], acts: list[dict], query_vec: list[float] | None) -> list[dict]:
    """The acts named by number, from their beginning in their order (within LINKED_DOCUMENT_CHARS,
    at most LINKED_DOCUMENTS of them) in place of their first passage. Only the transparency cards
    (the act with its attachments) when there are any: the line of the register of the acts job is
    one passage, already there, and would take half of the characters. Of a long act, also the
    passage closest to the question when the beginning does not have it («cosa dice la delibera
    n. 121 sulla FISI?»: the minutes of point 4 are on page 27), as document_passages gives it to a
    first passage."""
    sources = list(dict.fromkeys(c["source"] for c in acts if c.get("source")))
    sources = [s for s in sources if not _ACT_SOURCE_RE.search(s)] or sources
    docs = whole_documents(sources[:LINKED_DOCUMENTS], None, LINKED_DOCUMENT_CHARS)
    if not docs:
        return known
    cut = [d["source"] for d in docs if d["partial"]]
    for d in docs:
        d["text"] = _ACT_TEXT_NOTE.format(partial=_ACT_TEXT_PARTIAL if d.pop("partial") else "") + d["text"]
        d["known"] = True
    if cut and query_vec is not None and DOCUMENT_PASSAGES > 0:
        firsts = [a for a in acts if a.get("source") in cut]
        texts = " ".join(d["text"] for d in docs)
        docs += [p for p in document_passages(firsts, query_vec, limit=DOCUMENT_PASSAGES)
                 if p["text"].strip()[-200:] not in texts]   # the end: the beginning has the title lines
    log.info(f"Act texts: {len(docs)} from {', '.join(d['source'][-60:] for d in docs)}")
    given = {d["source"] for d in docs}
    # first, before the known facts: the question is about this act, and the facts that its words
    # bring («delibera di Consiglio», «testo») filled the RETRIEVAL_TOP_K places and cut it off
    return docs + [k for k in known if k.get("source") not in given]


def _dedup_chunks(chunks: list[dict]) -> list[dict]:
    """Removes chunks with identical text, keeping the first (highest score)."""
    seen_texts: set[str] = set()
    result = []
    for chunk in chunks:
        text = chunk.get("text", "").strip()
        if text and text not in seen_texts:
            seen_texts.add(text)
            result.append(chunk)
    return result


def _names_in(query: str) -> list[str]:
    """The names a question writes with capitals, two to four words («Giorgio Vanni»); of a longer
    run also the run without its first word, which may start the sentence («Quando Giorgio Vanni»)."""
    names: list[str] = []
    for m in _NAME_RE.finditer(query):
        words = m.group(0).split()
        names.append(" ".join(words))
        if len(words) > 2:
            names.append(" ".join(words[1:]))
    return list(dict.fromkeys(names))[:4]


def _name_hits(query: str, skip_sources: set[str]) -> list[dict]:
    """The passages that contain a name of the question (see vector_store.name_passages()), of the
    documents not already chosen."""
    hits: list[dict] = []
    for name in _names_in(query):
        for c in name_passages(name, limit=NAME_PASSAGES, max_documents=NAME_MAX_DOCUMENTS):
            if c["source"] not in skip_sources:
                skip_sources.add(c["source"])
                hits.append(c)
        if hits:
            break
    if hits:
        log.info(f"Name passages: {len(hits)} from {', '.join(c['source'][-60:] for c in hits)}")
    return hits[:NAME_PASSAGES]


def retrieve_context(query: str, top_k: int = RETRIEVAL_TOP_K, cited: list[str] | None = None) -> list[dict]:
    """
    Retrieves the most relevant chunks for the query.
    Pipeline: the documents the question links, known facts, acts asked for by number and grants
    to a named beneficiary → expand →
    hybrid search → dedup → filter → rerank → the newest news items of the topic when the question
    asks for the most recent thing → the transparency card of each resolution of the acts
    job among the chosen → passages of the attachments of the chosen pages → the
    passage of the chosen documents closest to the question → the latest yearly version of a chosen
    document when the search brought only an older one → the article asked for, if any → the pages
    the previous answers of the conversation linked (`cited`, see cited_links())
    """
    # the search is made with the words of the question, without the links of the documents it names
    asked, linked = _linked_sources(query)
    query = asked or query
    acts = _acts_by_number(query)
    known = _inject_known_facts(query) + acts + _grants_by_beneficiary(query)

    expanded_query = expand_query(query)
    query_vec = embed_query(expanded_query)

    # Detect embedding failure (zero vector) — use pure BM25
    vec_is_zero = all(v == 0.0 for v in query_vec[:10])
    if acts and not linked and _ACT_TEXT_RE.search(query):
        known = _with_act_texts(known, acts, None if vec_is_zero else query_vec)
    if linked:
        docs = whole_documents(linked, query_vec if asked and not vec_is_zero else None, LINKED_DOCUMENT_CHARS)
        for d in docs:
            d["text"] = _LINKED_NOTE.format(partial=_LINKED_PARTIAL if d.pop("partial") else "") + d["text"]
            d["known"] = True   # the page the question is about is listed under the answer
        log.info(f"Linked documents: {len(docs)} from {', '.join(d['source'][-60:] for d in docs)}")
        known = docs + known
    if vec_is_zero:
        log.warning("Zero embedding: falling back to pure BM25 for retrieval")
        chunks = hybrid_search(query_vec, expanded_query, top_k=top_k * 3,
                               vector_weight=0.0, bm25_weight=1.0)
        chunks = _dedup_chunks(chunks)
        # Lower threshold for pure BM25 (different scale from cosine similarity)
        chunks = [c for c in chunks if c["score"] >= 0.005]
    else:
        chunks = hybrid_search(query_vec, expanded_query, top_k=top_k * 3,
                               vector_weight=VECTOR_WEIGHT, bm25_weight=BM25_WEIGHT)
        chunks = _dedup_chunks(chunks)
        chunks = [c for c in chunks if c["score"] >= MIN_SIMILARITY]
    chunks = rerank(chunks, query)

    # Prepend the known facts, avoiding duplicates by source. Of an act named by number the search
    # keeps the passages the act does not already give: its first passage, or its beginning, is not
    # the part the question is about («sei certo che la delibera n. 121 parli di scioperi?»: the
    # mobilisation is in the minutes on page 27, which the search found and this filter dropped).
    known_sources = {k["source"] for k in known}
    act_sources = {a["source"] for a in acts if a.get("source")}
    given = " ".join(k["text"] for k in known if k.get("source") in act_sources)
    chunks = [c for c in chunks if c.get("source") not in known_sources
              or (c["source"] in act_sources and c.get("text", "").strip()[-200:] not in given)]
    # the passages of those acts the search found come after the RETRIEVAL_TOP_K places, not in them:
    # the known facts the words of the question bring can take all of them
    act_hits = [c for c in chunks if c.get("source") in act_sources][:ACT_SEARCH_PASSAGES]
    chunks = [c for c in chunks if c not in act_hits]
    if act_hits:
        log.info(f"Act search passages: {len(act_hits)} from {', '.join(c['source'][-60:] for c in act_hits)}")
    first = (known + chunks)[:top_k] + act_hits
    # a name the semantic search does not see: its passages come after the places, as the act's do
    first += _name_hits(query, {c.get("source", "") for c in first})
    if LATEST_NEWS_PASSAGES > 0 and not vec_is_zero and _RECENT_RE.search(query):
        first += _latest_news(query_vec, first)
    chosen = _with_followups(_with_act_cards(first, query))
    if ATTACHMENT_PASSAGES > 0 and not vec_is_zero:
        # the PDFs linked by the chosen pages (a regulation, a fee table): their passage closest to
        # the question, which the search over the whole index may have left out
        pages = [c["source"] for c in chosen if c.get("source") and c.get("doc_type") != "pdf"]
        try:
            extra = attachment_passages(pages, query_vec, limit=ATTACHMENT_PASSAGES,
                                        min_score=MIN_SIMILARITY,
                                        skip_sources={c.get("source", "") for c in chosen})
        except (ValueError, OSError) as e:
            log.warning(f"Attachment passages skipped: {e}")
            extra = []
        if extra:
            log.info(f"Attachment passages: {len(extra)} from {', '.join(c['source'][-60:] for c in extra)}")
        chosen += extra
    if DOCUMENT_PASSAGES > 0 and not vec_is_zero:
        more = document_passages(chosen, query_vec, limit=DOCUMENT_PASSAGES)
        if more:
            log.info(f"Document passages: {len(more)} from {', '.join(c['source'][-60:] for c in more)}")
            chosen = _dedup_chunks(chosen + more)
        if not re.search(r"\b20[0-4]\d\b", query):
            # an older yearly version was chosen and the latest one did not come up at all
            newer = latest_version_passages(chosen, query_vec, limit=DOCUMENT_PASSAGES)
            if newer:
                log.info(f"Latest version passages: {len(newer)} from {', '.join(c['source'][-60:] for c in newer)}")
                chosen = _dedup_chunks(newer + chosen)
    article = parse_article_query(query)
    if article is not None and chosen:
        # the passage where that article starts, in the documents chosen (and the PDFs their pages
        # link): the search finds the regulation, not the article, which is a number
        found = article_passages([c["source"] for c in chosen if c.get("source")], article)
        if found:
            log.info(f"Article {article}: {len(found)} passages from {', '.join(c['source'][-60:] for c in found)}")
            chosen = _dedup_chunks(found + chosen)
    if cited and CITED_DOCUMENTS > 0:
        try:
            chosen += _cited_documents(cited, None if vec_is_zero else query_vec, chosen)
        except (ValueError, OSError) as e:
            log.warning(f"Cited documents skipped: {e}")
    return _with_act_labels(chosen)


def _latest_news(query_vec: list[float], chosen: list[dict]) -> list[dict]:
    """The newest news items of the topic of a question that asks for the most recent thing, those
    not already among the chosen passages (see LATEST_NEWS_PASSAGES)."""
    try:
        found = latest_news(query_vec, chosen, limit=LATEST_NEWS_PASSAGES)
    except (ValueError, OSError) as e:
        log.warning(f"Latest news skipped: {e}")
        return []
    if found:
        log.info(f"Latest news: {len(found)} from {', '.join(c['source'][-60:] for c in found)}")
    return found


def _retrieve_spelled(query: str, cited: list[str]) -> tuple[list[dict], str]:
    """retrieve_context(), and when it finds nothing, once more with the misspelled words of the
    question corrected (api/typos.py). Gives the passages and the question they were searched with."""
    chunks = retrieve_context(query, cited=cited)
    if chunks:
        return chunks, query
    words = typos.vocabulary(_KNOWN_FACTS + _dynamic_known_facts(), _SYNONYMS)
    fixed = typos.corrected(query, words, index_knows)
    if fixed == query:
        return chunks, query
    return retrieve_context(fixed, cited=cited), fixed


def _with_act_labels(chunks: list[dict]) -> list[dict]:
    """Which act each passage is of («Ordinanza n. 34 del 31/07/2026»), for the passages of the acts
    of the transparency section: the label of the source says it (build_context_block). An act read
    in full gives its number and date in its first passage only; the others carry its subject, and
    two orders with the same subject (summer 2026: one for July, one for August) were told as one."""
    sources = [c.get("source", "") for c in chunks if "admin" not in c]   # not the known facts
    try:
        labels = act_labels(sources) if sources else {}
    except (ValueError, OSError) as e:
        log.warning(f"Act labels skipped: {e}")
        return chunks
    for c in chunks:
        label = labels.get(c.get("source", "")) if "admin" not in c else None
        if label:
            c["act"] = label
    return chunks


_FAKE_LABEL_RE = re.compile(r"^[ \t]*\[\s*Fonte\s+\d+\s*:", re.IGNORECASE | re.MULTILINE)
_FAKE_RULE_RE = re.compile(r"^[ \t]*-{3,}[ \t]*$", re.MULTILINE)
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _one_line(text: str, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()[:limit]


def _untrusted(text: str) -> str:
    """The text of a passage comes from pages and files that anybody may have written: it must
    not be able to imitate the labels and separators that frame the passages in the prompt."""
    return _FAKE_RULE_RE.sub("—", _FAKE_LABEL_RE.sub("(Fonte", text))


def build_context_block(chunks: list[dict]) -> str:
    """Formats the chunks with enriched metadata for the prompt."""
    if not chunks:
        return ""
    parts = []
    for i, chunk in enumerate(chunks, 1):
        # Label enriched with metadata
        label_parts = [f"Fonte {i}: {_one_line(chunk.get('display_title') or chunk['title'])}"]
        if is_act_label(chunk.get("act", "")):
            label_parts.append(f"atto={chunk['act']}")
        if chunk.get("category"):
            label_parts.append(f"tipo={_one_line(chunk['category'], 40)}")
        if chunk.get("service_status"):
            label_parts.append(f"stato={_one_line(chunk['service_status'], 40)}")
        if chunk.get("date") and _DATE_RE.fullmatch(str(chunk["date"])[:10]):
            label_parts.append(f"aggiornato={str(chunk['date'])[:10]}")
        # Omit the link for migrated domains (it would be dead): the LLM cites only
        # the title. The original URL stays in the metadata for possible remapping.
        source = chunk.get("source", "")
        if source and not is_migrated_source(source):
            label_parts.append(source)
        source_label = f"[{' — '.join(label_parts)}]"
        parts.append(f"{source_label}\n{_untrusted(chunk['text'])}")
    return "\n\n---\n\n".join(parts)


_URL_HOST_RE = re.compile(r"https?://([^\s/:?#)\]>\"\']+)", re.IGNORECASE)


def _links_in(text: str) -> set[str]:
    """The pages a text links to, as url_key() keys; a bare host (a home page) is not a page."""
    keys = {url_key(u.rstrip(".,;:!?")) for u in _URL_RE.findall(text or "")}
    return {k for k in keys if "/" in k}


# «Delibera n. 147 del 12/10/2026», «delibera n. 147 del 12 ottobre 2026»: an act named in an answer
_ANSWER_ACT_RE = re.compile(
    r"(?:\bn\.|\bn°|\bnumero)\s*(\d{1,6})\s+del\s+"
    r"(\d{1,2}[/.]\d{1,2}[/.]\d{4}|\d{1,2}°?\s+(?:" + "|".join(_MONTHS) + r")\s+\d{4})\b",
    re.IGNORECASE)
_LABEL_ACT_RE = re.compile(r"n\. (\d{1,6}) del (\d\d/\d\d/\d{4})$")


def _acts_named(text: str) -> set[tuple[int, str]]:
    """(number, dd/mm/yyyy) of the acts a text names by number and date."""
    return {(int(number), d) for number, date in _ANSWER_ACT_RE.findall(text or "")
            for d in _query_dates(date)}


def shown_sources(answer_text: str, sources: list[dict]) -> list[dict]:
    """The sources listed under an answer: those it cites, not every passage the model was given.

    Listing all of them put under the answer old news items and unrelated files that only
    happened to be retrieved. A source is cited when the answer carries its link or its title, a
    link written inside its passage (a known fact pointing to a page of its own), or the number and
    date of the act it is («Delibera n. 147 del 12/10/2026», the label the prompt gives the model:
    an act is named that way, and its long title is not copied); a bare host, as in
    "visit https://www.example.it", cites nothing. When the answer cites none (it asks to be more
    specific, finds nothing, quotes only a fact's phone numbers) the known facts it was given are
    listed: they are written by the administrator, any other passage would be noise. Takes the
    sources returned by answer() and drops their internal fields.
    """
    links = _links_in(answer_text)
    text = (answer_text or "").lower()
    acts = _acts_named(answer_text)

    def cited(s: dict) -> bool:
        if s.get("url") and url_key(s["url"]) in links:
            return True
        if links & set(s.get("links", ())):
            return True
        m = _LABEL_ACT_RE.search(s.get("act") or "")
        if m and (int(m[1]), m[2]) in acts:
            return True
        title = (s.get("title") or "").split(" - ")[0].strip().lower()
        return len(title) >= 15 and title in text

    picked = [s for s in sources if cited(s)] or [s for s in sources if s.get("known")]
    return [{k: v for k, v in s.items() if k not in ("known", "links", "act")} for s in picked]


_EXAMPLE_HOSTS = {"esempio.it", "example.it", "example.com", "example.org", "example.net"}


def link_hosts(messages: list[dict], query: str, chunks: list[dict] | None = None) -> list[str]:
    """Hosts the answer may link to: the site's own, the hosts in the instructions, the hosts
    written in the known facts of config/known_facts.json (written by the administrator) and the
    hosts of the sources of the passages. Not the hosts written inside the other passages, the
    dynamic facts included: a document anybody can publish must not be able to make an address of
    its own clickable. A link to any other address is something the model made up or was talked into."""
    given = " ".join(m["content"] for m in messages if m["role"] == "system")
    given += " " + " ".join(str(c.get("text", "")) for c in chunks or [] if c.get("admin") is True)
    hosts = {h.lower().rstrip(".") for h in _URL_HOST_RE.findall(given)} - _EXAMPLE_HOSTS   # the example in the instructions
    for c in chunks or []:
        m = _URL_HOST_RE.match(str(c.get("source", "")))
        if m:
            hosts.add(m.group(1).lower().rstrip("."))
    # the address of the authority that issues the alerts is written by the administrator in the configuration
    for d in [SITE_URL, *CRAWL_ALLOWED_DOMAINS, str(WEATHER_ALERTS.get("authority_url") or "")]:
        h = (_URL_HOST_RE.search(d).group(1) if d.startswith("http") else d).lower().strip().rstrip(".")
        if h:
            hosts.add(h)
    return sorted(hosts)


# Phone numbers: an Italian landline (0 + area code), a mobile (3xx), a toll-free or shared-cost
# number (80x, 84x), optionally with +39/0039, the groups split by spaces, dots or dashes.
_PHONE_RE = re.compile(
    r"(?<![\w.,/+-])(?:(?:\+|00)39[\s.-]?)?"
    r"(?:0\d{1,3}|3\d{2}|8[04]\d)"
    r"(?:[ \t.-]?\d{2,4}){1,4}"
    r"(?![\w/]|[.,-]\d)"
)
# Not phone numbers: dates (03.11.2026), times (08.30-13.00), amounts with thousands (800.000)
_NOT_PHONE_RE = re.compile(r"\d{1,2}[.-]\d{1,2}[.-]\d{2,4}"
                           r"|\d{1,2}[.:]\d{2}(?:\s?-\s?\d{1,2}(?:[.:]\d{2})?)?"
                           r"|\d{1,3}(?:\.\d{3})+")
# "0735 794234-235": the second number differs only in its last digits
_PHONE_RANGE_RE = re.compile(r"(\d[\d\s.]{4,}\d)\s?[-/]\s?(\d{1,4})(?!\d)")
_AREA_CODE_RE = re.compile(r"^0\d{1,3}")
PHONE_NOT_IN_SOURCES = {"it": "(numero non presente nelle fonti)", "en": "(number not in the sources)"}


def _phone_digits(number: str) -> str:
    digits = re.sub(r"\D", "", number)
    return re.sub(r"^(?:0039|39)(?=[03]\d{5})", "", digits) if number.lstrip().startswith(("+", "00")) else digits


def phone_digits_given(messages: list[dict], chunks: list[dict] | None = None) -> str:
    """Every phone number the model was given (instructions, passages, known facts, the earlier
    turns, the question), as digits joined by spaces: the numbers an answer may contain."""
    given = " ".join(str(m.get("content", "")) for m in messages)
    given += " " + " ".join(str(c.get("text", "")) for c in chunks or [])
    found = []
    for m in _PHONE_RANGE_RE.finditer(given):   # "794234-235" also gives 794235
        first, tail = re.sub(r"\D", "", m.group(1)), m.group(2)
        if len(tail) < len(first):
            found.append(first[: len(first) - len(tail)] + tail)
    found += [_phone_digits(m.group(0)) for m in _PHONE_RE.finditer(given)]
    # also each run of digits split only by spaces or dots: "0735 7941" written over a line break
    found += [re.sub(r"\D", "", r) for r in re.findall(r"\d[\d \t.]{4,}\d", given)]
    return " " + " ".join(found) + " "


def _phone_known(number: str, given: str) -> bool:
    digits = _phone_digits(number)
    if len(digits) < 6 or digits in given:
        return True
    local = _AREA_CODE_RE.sub("", digits)   # "0735 794451" when the source wrote only "794451"
    return len(local) >= 6 and f" {local}" in given


def guard_phones(text: str, given: str, language: str = "it") -> str:
    """Replaces the phone numbers of an answer that the model was not given: a number it made up
    (a «centralino 0735 794111» that exists nowhere) would send a citizen to a wrong number in the
    name of the organisation. Dates, times and amounts are left alone."""
    note = PHONE_NOT_IN_SOURCES.get(language, PHONE_NOT_IN_SOURCES["it"])

    def fix(m: re.Match) -> str:
        number = m.group(0)
        if _NOT_PHONE_RE.fullmatch(number) or _phone_known(number, given):
            return number
        return note
    return _PHONE_RE.sub(fix, text)


# The tail of a streamed text that may still be the start of a phone number: digits, +, and the
# separators between groups. Held back until the next token shows where the number ends.
_OPEN_TAIL_RE = re.compile(r"[\d+][\d\s.+-]*$")


async def guard_phones_stream(gen: AsyncGenerator[str, None], given: str,
                              language: str = "it") -> AsyncGenerator[str, None]:
    """guard_phones() on a streamed answer: a number is checked once it is complete, so the
    trailing digits of each token wait for the next one."""
    pending = ""
    async for token in gen:
        pending += token
        m = _OPEN_TAIL_RE.search(pending)
        cut = m.start() if m else len(pending)
        if cut:
            yield guard_phones(pending[:cut], given, language)
            pending = pending[cut:]
    if pending:
        yield guard_phones(pending, given, language)


_WEEKDAYS_IT = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
_WEEKDAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def build_prompt(
    query: str,
    context: str,
    language: str = "it",
    history: list[dict] | None = None,
    topic_query: str | None = None,
) -> list[dict]:
    """
    Builds the messages for the LLM in chat format.
    Supports conversational history (list of {"role", "content"}).

    topic_query: standalone version of the question (see contextualize_query),
                 used only to identify the competent office; the QUESTION
                 shown to the model stays the user's original one.
    """
    system = SYSTEM_PROMPT_IT if language == "it" else SYSTEM_PROMPT_EN

    office_hint = suggest_office(topic_query or query)
    # Today's date: lets the model tell whether deadlines and calls have already passed. The day of
    # the week too, so that "this weekend" or "tomorrow" need no calendar arithmetic by the model, and
    # the next two days: on 30 November the model called 2 December «domani» (twice), as if November
    # had 31 days.
    now = now_local()
    if language == "it":
        days = [f"{_WEEKDAYS_IT[d.weekday()]} {d:%d/%m/%Y}" for d in (now + timedelta(days=i) for i in range(3))]
        today = f"(Data di oggi: {days[0]}; domani: {days[1]}; dopodomani: {days[2]})\n"
    else:
        days = [f"{_WEEKDAYS_EN[d.weekday()]} {d:%Y-%m-%d}" for d in (now + timedelta(days=i) for i in range(3))]
        today = f"(Today's date: {days[0]}; tomorrow: {days[1]}; the day after tomorrow: {days[2]})\n"
    # The language of the answer, said again next to the question: the assistant answers in Italian
    # or in English (see detect_language()), and a rule far above, in the instructions, is not
    # enough for a question in a third language, which pulls the answer into that language.
    today = (("(Scrivi la risposta in italiano, in qualunque lingua sia la domanda.)\n" if language == "it"
              else "(Write the answer in English, whatever the language of the question.)\n") + today)

    if context:
        # The competent office is provided even when context is present, as a
        # fallback: if the retrieved chunks are off-topic (e.g. a service
        # question that pulls in budget documents), the model must be able to
        # direct the user to the right office instead of answering from
        # irrelevant documents. It is conditional: if the context really
        # answers, the model ignores it.
        office_text = (
            f"\n\n(Se il CONTESTO non risponde davvero alla DOMANDA, NON "
            f"rispondere usando quei documenti: dichiara che non hai "
            f"l'informazione specifica e indica l'ufficio competente. {office_hint})"
            if office_hint else ""
        )
        user_content = (
            f"CONTESTO (estratto dalla base di conoscenza — usa SOLO queste informazioni):\n\n"
            f"{context}\n\n"
            f"---\n\n"
            f"{today}DOMANDA: {query}{office_text}"
        )
    else:
        office_text = f"\n\n{office_hint}" if office_hint else ""
        user_content = (
            f"{today}DOMANDA: {query}\n\n"
            f"(Non ho trovato nella base di conoscenza informazioni specifiche "
            f"su questo argomento. Dillo chiaramente all'utente.{office_text})"
        )

    # The answer is written from the user's words; when the follow-up was recomposed for retrieval
    # (a one-word answer to a clarification, a pronoun), the standalone form says what is being asked.
    if topic_query and topic_query.strip() and topic_query.strip() != query.strip():
        user_content = user_content.replace(
            f"DOMANDA: {query}",
            f"DOMANDA: {query}\n(letta nel contesto della conversazione: {topic_query.strip()})", 1)

    messages = [{"role": "system", "content": system}]

    # Add conversation history (max 3 turns)
    if history:
        messages.extend(history[-6:])  # max 3 turns = 6 messages

    messages.append({"role": "user", "content": user_content})
    return messages


# Function words that tell Italian from English. Words the two languages share ("a", "i", "in",
# "no", "come", "per", "me", "o", "e", "so", "ha", "sale", "data") are in neither set.
_IT_WORDS = frozenset({
    "il", "lo", "la", "gli", "le", "un", "uno", "una", "di", "del", "dello", "della", "dei", "degli",
    "delle", "al", "allo", "alla", "ai", "agli", "alle", "da", "dal", "dallo", "dalla", "dai", "dalle",
    "nel", "nello", "nella", "nei", "negli", "nelle", "con", "su", "sul", "sullo", "sulla", "sui",
    "sulle", "tra", "fra", "ed", "che", "chi", "cosa", "cos", "dove", "quando", "perché", "perche",
    "quanto", "quanta", "quanti", "quante", "quale", "quali", "non", "è", "sono", "sei", "siamo", "ho",
    "hai", "abbiamo", "hanno", "devo", "devi", "deve", "dobbiamo", "posso", "puoi", "può", "possiamo",
    "voglio", "vorrei", "vuole", "mi", "ti", "si", "ci", "vi", "mio", "mia", "miei", "mie", "tuo",
    "tua", "suo", "sua", "nostro", "nostra", "questo", "questa", "questi", "queste", "quello", "quella",
    "serve", "servono", "anche", "più", "piu", "se", "ma", "già", "oggi", "ieri", "qui", "qualcuno",
    "qualcosa", "ciao", "salve", "grazie", "buongiorno", "buonasera", "orario", "orari", "ufficio",
    "comune", "servizio", "documenti", "informazioni",
})
_EN_WORDS = frozenset({
    "the", "an", "of", "to", "and", "or", "is", "are", "was", "were", "be", "been", "do", "does", "did",
    "can", "could", "should", "would", "will", "shall", "may", "must", "have", "has", "had", "you",
    "he", "she", "we", "they", "my", "your", "his", "her", "our", "their", "its", "it", "this", "that",
    "these", "those", "what", "where", "when", "who", "whom", "whose", "why", "how", "which", "not",
    "yes", "for", "from", "with", "at", "on", "by", "about", "into", "if", "but", "there", "here",
    "need", "needs", "want", "wants", "get", "got", "please", "hello", "hi", "thanks", "thank", "much",
    "many", "any", "some", "someone", "something", "office", "service", "documents", "information",
    "opening", "hours", "tourist",
})
_LANG_WORD_RE = re.compile(r"[a-zàèéìòù]+")


def _language_scores(text: str) -> tuple[int, int]:
    words = _LANG_WORD_RE.findall((text or "").lower())
    return sum(w in _IT_WORDS for w in words), sum(w in _EN_WORDS for w in words)


def detect_language(text: str, history: list[dict] | None = None) -> str:
    """
    Detects the language of the question: 'it' or 'en', the two languages the assistant answers in.

    Counts the function words of each language (articles, prepositions, pronouns, auxiliaries):
    a question has them whatever it is about, whereas a short list of topic words ("how", "where",
    "office") missed questions such as "I lost my wallet in the town centre", which then got the
    Italian instructions. A question with no evidence either way ("ok", "TARI?", a name) takes the
    language of the user's previous turns, the most recent first; without any, Italian.
    """
    it_score, en_score = _language_scores(text)
    if it_score == en_score:
        for turn in reversed(history or []):
            if turn.get("role") != "user":
                continue
            it_prev, en_prev = _language_scores(turn.get("content", ""))
            if it_prev != en_prev:
                return "en" if en_prev > it_prev else "it"
    return "en" if en_score > it_score else "it"


# ---------------------------------------------------------------------------
# Contextualising the question for retrieval
# ---------------------------------------------------------------------------
#
# Retrieval works only on the current question's text: in a dialogue, a
# follow-up such as "ma quali sono i requisiti per avere il beneficio?" no
# longer contains the topic ("sconto autobus") and pulls in off-topic documents,
# even though the model receives the history. Here the question is rewritten in standalone
# form (only when there is history) and used for search, known facts and the competent
# office; the model still gets the original question + history.

_REWRITE_SYSTEM = (
    "Riscrivi l'ultimo messaggio dell'utente come una domanda autonoma, "
    "comprensibile senza leggere la conversazione precedente, nella stessa "
    "lingua del messaggio. Esplicita l'argomento a cui si riferiscono pronomi "
    "e riferimenti impliciti (per esempio 'il beneficio', 'lo sconto', "
    "'questo servizio', 'quell'ufficio') usando le parole della conversazione. "
    "Non rispondere, non aggiungere informazioni, non cambiare il senso. "
    "Non aggiungere nomi di luoghi, città o enti che l'utente non ha scritto "
    "(la conversazione riguarda già il sito su cui si trova l'assistente). "
    "Se l'assistente ha appena chiesto una precisazione (per esempio quale "
    "servizio, quale ufficio, quale pratica) e il messaggio è la risposta, "
    "anche di una sola parola, ricomponi la richiesta originale dell'utente "
    "con quella precisazione (per esempio 'Zautte' dopo 'Ho perso la password' "
    "diventa 'Ho perso la password di Zautte'). "
    "Se il messaggio è già autonomo o introduce un argomento nuovo, "
    "restituiscilo invariato. Rispondi SOLO con la domanda riscritta, "
    "su una riga, senza virgolette né commenti."
)
_REWRITE_MAX_TURN_CHARS = 600   # characters of each history turn included in the prompt
_REWRITE_MAX_LEN = 400          # beyond this length the rewrite is suspect


def _fallback_contextualize(query: str, history: list[dict]) -> str:
    """Model-free contextualisation: appends the user's last question.

    Less precise than the rewrite, but brings the keywords
    of the previous turn into retrieval when the model is unreachable."""
    prev = next(
        (m.get("content", "") for m in reversed(history) if m.get("role") == "user"),
        "",
    )
    prev = re.sub(r"\s+", " ", prev).strip()
    return f"{query} {prev}".strip() if prev else query


def _rewrite_prompt(query: str, history: list[dict]) -> list[dict]:
    lines = []
    for m in history[-6:]:
        who = "Utente" if m.get("role") == "user" else "Assistente"
        text = re.sub(r"\s+", " ", m.get("content", "")).strip()
        if len(text) > _REWRITE_MAX_TURN_CHARS:
            text = text[:_REWRITE_MAX_TURN_CHARS] + "…"
        lines.append(f"{who}: {text}")
    user_content = (
        "Conversazione precedente:\n" + "\n".join(lines)
        + f"\n\nUltimo messaggio dell'utente da riscrivere: {query}"
    )
    return [
        {"role": "system", "content": _REWRITE_SYSTEM},
        {"role": "user", "content": user_content},
    ]


async def contextualize_query(
    query: str,
    history: list[dict] | None,
    uid: str | None = None,
) -> str:
    """Returns the question in standalone form for retrieval.

    Without history (or with QUERY_REWRITE off) returns the question
    unchanged. On a model error it uses the deterministic fallback:
    the function must never make the answer fail."""
    if not history:
        return query
    if not QUERY_REWRITE:
        return _fallback_contextualize(query, history)
    try:
        messages = _rewrite_prompt(query, history)
        if _USES_CLAUDE:
            text = await _rewrite_claude(messages, uid=uid)
        elif _USES_OPENAI:
            text = await _rewrite_openai(messages, uid=uid)
        else:
            text = await generate_ollama(messages)
        text = text.strip().splitlines()[0].strip().strip('"«»\'') if text.strip() else ""
        if not text or len(text) > _REWRITE_MAX_LEN:
            return _fallback_contextualize(query, history)
        return text
    except Exception:
        log.warning("Question rewrite failed: using the fallback", exc_info=True)
        return _fallback_contextualize(query, history)


async def _rewrite_claude(messages: list[dict], uid: str | None = None) -> str:
    """Short, non-streaming call for rewriting the question."""
    system_content = next(
        (m["content"] for m in messages if m["role"] == "system"), ""
    )
    user_messages = [m for m in messages if m["role"] != "system"]
    response = await _claude_client().with_options(timeout=20.0).messages.create(
        model=_REWRITE_MODEL,
        system=system_content,
        messages=user_messages,
        **_model_options(_REWRITE_MODEL, temperature=0.0, max_tokens=200),
    )
    try:
        if response.usage:
            _record_tokens(response.usage.input_tokens, response.usage.output_tokens,
                           _REWRITE_MODEL, uid=uid)
    except (AttributeError, TypeError, ValueError) as exc:
        log.debug("Token count not recorded: %s", exc)
    return _text_of(response)


# ---------------------------------------------------------------------------
# Generation with an OpenAI-compatible API
# ---------------------------------------------------------------------------

def _openai_done(result: dict, model: str, uid: str | None) -> None:
    """After an answer of the provider: the incident, if any, is over; tokens and cost recorded."""
    maintenance.recovered()
    usage = result.get("usage")
    if usage:
        _record_tokens(usage["in"], usage["out"], model, uid=uid)


async def _rewrite_openai(messages: list[dict], uid: str | None = None) -> str:
    """Short, non-streaming call for rewriting the question."""
    result = await asyncio.wait_for(
        openai_llm.chat(messages, OPENAI_REWRITE_MODEL, temperature=0.0, max_tokens=200), timeout=20.0)
    usage = result.get("usage")
    if usage:
        _record_tokens(usage["in"], usage["out"], OPENAI_REWRITE_MODEL, uid=uid)
    return result["text"]


async def generate_openai(messages: list[dict], uid: str | None = None) -> str:
    """Calls the OpenAI-compatible model and returns the complete answer.

    uid: opaque id of the user who sent the question (for the cost history)."""
    result = await openai_llm.chat(openai_llm.with_answer_note(messages), OPENAI_MODEL, temperature=0.3,
                                   max_tokens=OPENAI_MAX_TOKENS)
    _openai_done(result, OPENAI_MODEL, uid)
    text = result["text"]
    if result.get("finish") == "content_filter":
        log.warning("The model refused the request")
        text = (text + "\n\n" + _REFUSAL_TEXT).strip()
    return text


async def stream_openai(messages: list[dict], uid: str | None = None) -> AsyncGenerator[str, None]:
    """Calls the OpenAI-compatible model in streaming mode.

    uid: opaque id of the user who sent the question (for the cost history)."""
    result: dict = {}
    sent = False
    async for text in openai_llm.chat_stream(openai_llm.with_answer_note(messages), OPENAI_MODEL,
                                             temperature=0.3, max_tokens=OPENAI_MAX_TOKENS, result=result):
        sent = True
        yield text
    _openai_done(result, OPENAI_MODEL, uid)
    if result.get("finish") == "content_filter":
        log.warning("The model refused the request")
        yield ("\n\n" if sent else "") + _REFUSAL_TEXT


# ---------------------------------------------------------------------------
# Generation with Ollama
# ---------------------------------------------------------------------------

# Connecting and each wait for data are bounded; the whole answer within OLLAMA_CHAT_TIMEOUT.
_OLLAMA_HTTP_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0)


async def generate_ollama(messages: list[dict]) -> str:
    """Calls Ollama in non-streaming mode and returns the complete answer."""
    payload = {
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": 0.3,
            "top_p": 0.9,
            "num_predict": 1024,
            "num_ctx": 4096,
        },
    }
    async with asyncio.timeout(OLLAMA_CHAT_TIMEOUT), httpx.AsyncClient(timeout=_OLLAMA_HTTP_TIMEOUT) as client:
        resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["message"]["content"].strip()


async def stream_ollama(messages: list[dict]) -> AsyncGenerator[str, None]:
    """Calls Ollama in streaming mode, yielding tokens progressively. Retries once on 500."""
    import asyncio as _asyncio
    payload = {
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": True,
        "options": {"temperature": 0.3, "top_p": 0.9, "num_predict": 512, "num_ctx": 3072},
    }
    last_exc: Exception = RuntimeError("Ollama non disponibile")
    deadline = _asyncio.get_running_loop().time() + OLLAMA_CHAT_TIMEOUT
    for attempt in range(2):
        if attempt > 0:
            await _asyncio.sleep(3)
        try:
            async with (
                httpx.AsyncClient(timeout=_OLLAMA_HTTP_TIMEOUT) as client,
                client.stream("POST", f"{OLLAMA_BASE_URL}/api/chat", json=payload) as resp,
            ):
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if _asyncio.get_running_loop().time() > deadline:
                        log.warning("Ollama answer stopped after %d s", OLLAMA_CHAT_TIMEOUT)
                        return
                    if not line:
                        continue
                    try:
                        chunk = _json.loads(line)
                        token = chunk.get("message", {}).get("content", "")
                        if token:
                            yield token
                        if chunk.get("done"):
                            return
                    except _json.JSONDecodeError:
                        continue
                return
        except httpx.HTTPStatusError as e:
            last_exc = e
            log.warning(f"Ollama HTTP {e.response.status_code} (attempt {attempt+1}/2)")
            continue
        except Exception:
            raise
    raise last_exc


# ---------------------------------------------------------------------------
# Generation with the Claude API
# ---------------------------------------------------------------------------

async def generate_claude(messages: list[dict], uid: str | None = None) -> str:
    """Calls Claude (direct API or Bedrock) and returns the complete answer.

    uid: opaque id of the user who sent the question (for the cost history)."""
    system_content = next(
        (m["content"] for m in messages if m["role"] == "system"), ""
    )
    user_messages = [m for m in messages if m["role"] != "system"]

    response = await _claude_client().messages.create(
        model=_ANSWER_MODEL,
        system=system_content,
        messages=user_messages,
        **_model_options(_ANSWER_MODEL, temperature=0.3, max_tokens=CLAUDE_MAX_TOKENS),
    )
    maintenance.recovered()   # the provider answered: a maintenance incident, if any, is over
    try:
        if response.usage:
            _record_tokens(response.usage.input_tokens, response.usage.output_tokens,
                           _ANSWER_MODEL, uid=uid)
    except (AttributeError, TypeError, ValueError) as exc:
        log.debug("Token count not recorded: %s", exc)
    text = _text_of(response)
    if response.stop_reason == "refusal":
        log.warning("The model refused the request")
        text = (text + "\n\n" + _REFUSAL_TEXT).strip()
    return text


async def stream_claude(messages: list[dict], uid: str | None = None) -> AsyncGenerator[str, None]:
    """Calls Claude (direct API or Bedrock) in streaming mode.

    uid: opaque id of the user who sent the question (for the cost history)."""
    system_content = next(
        (m["content"] for m in messages if m["role"] == "system"), ""
    )
    user_messages = [m for m in messages if m["role"] != "system"]

    async with _claude_client().messages.stream(
        model=_ANSWER_MODEL,
        system=system_content,
        messages=user_messages,
        **_model_options(_ANSWER_MODEL, temperature=0.3, max_tokens=CLAUDE_MAX_TOKENS),
    ) as stream:
        sent = False
        async for text in stream.text_stream:
            sent = sent or bool(text)
            yield text
        maintenance.recovered()   # the provider streamed a whole answer: the incident, if any, is over
        try:
            final = await stream.get_final_message()
        except (AttributeError, TypeError, ValueError) as exc:
            log.debug("Final message not available: %s", exc)
            final = None
        if final and final.stop_reason == "refusal":
            log.warning("The model refused the request")
            yield ("\n\n" if sent else "") + _REFUSAL_TEXT
        try:
            if final and final.usage:
                _record_tokens(final.usage.input_tokens, final.usage.output_tokens,
                               _ANSWER_MODEL, uid=uid)
        except (AttributeError, TypeError, ValueError) as exc:
            log.debug("Token count not recorded: %s", exc)


# ---------------------------------------------------------------------------
# Answer cache (in-memory, simple LRU)
# ---------------------------------------------------------------------------

import hashlib as _hashlib
import json as _json
import time as _time
from collections import Counter as _Counter
from collections import OrderedDict
from datetime import timedelta as _timedelta
from pathlib import Path as _Path

# Log of unanswered queries to identify content gaps
_GAPS_LOG = _Path(__file__).parent.parent / "data" / "gaps.jsonl"


def _log_gap(query: str, chunks_found: int, weak: bool = False, rid: str | None = None,
             rewritten: bool = False):
    """Records queries with 0 chunks or weak retrieval (without personal data).

    weak=True means chunks were found but with low relevance (below
    RETRIEVAL_CONFIDENCE): cases that escape the 0-chunk log but often
    produce poor answers. rid: question identifier (see
    api/datalog.py), used to delete it on request.
    """
    try:
        _GAPS_LOG.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": now_local().isoformat(timespec="seconds"),
            "query": query[:200],
            "chunks": chunks_found,
            "weak": weak,
        }
        if rid:
            entry["rid"] = rid
        if rewritten:
            entry["rewritten"] = True   # retrieval used the question rewritten with the previous turns
        with file_lock(_GAPS_LOG), open(_GAPS_LOG, "a", encoding="utf-8") as f:
            f.write(dump_line(entry) + "\n")
    except (OSError, TypeError, ValueError) as exc:
        log.debug("Gap log not written: %s", exc)

_CACHE_MAX = 200  # max cached answers
_response_cache: OrderedDict = OrderedDict()
_retrieval_slots = asyncio.Semaphore(4)   # concurrent retrievals (embedding requests to Ollama)

_STATS_FILE = _Path(__file__).parent.parent / "data" / "stats.json"

_query_count: int = 0
_response_times: list[float] = []
_query_freq: _Counter = _Counter()
_query_seen: dict[str, float] = {}   # question -> when it was last asked (for RETENTION_STATS_DAYS)
_hour_counts: list[int] = [0] * 24

# Token tracking (Claude and OpenAI-compatible providers)
_token_in_total: int = 0
_token_out_total: int = 0
_token_cost_total: float = 0.0
_token_history: list[dict] = []   # last 100 records
_TOKEN_HISTORY_MAX = 100

# USD prices per million tokens (input, output), Anthropic API price list
_MODEL_PRICING: dict[str, tuple[float, float]] = {
    "claude-opus-4-7":   (5.00, 25.00),
    "claude-sonnet-5":    (2.00, 10.00),   # also claude-sonnet-5-5
    "claude-sonnet-4-6":  (3.00, 15.00),
    "claude-haiku-4-5":   (1.00,  5.00),
}
# On Bedrock the geographic profiles (eu., us., ...) cost about 10% more
_BEDROCK_GEO_PREFIXES = ("eu.", "us.", "jp.", "apac.", "au.", "ca.")
_BEDROCK_GEO_MARKUP = 1.10


def _cost_usd(in_tok: int, out_tok: int, model: str) -> float:
    if _USES_OPENAI:   # the installation's own price list (OPENAI_PRICE_IN / OPENAI_PRICE_OUT)
        return (in_tok * OPENAI_PRICE_IN + out_tok * OPENAI_PRICE_OUT) / 1_000_000
    # Bedrock id: "eu.anthropic.claude-sonnet-4-6" → "claude-sonnet-4-6" (estimate)
    markup = _BEDROCK_GEO_MARKUP if model.startswith(_BEDROCK_GEO_PREFIXES) else 1.0
    base = model.split("anthropic.", 1)[1] if "anthropic." in model else model
    for prefix, (p_in, p_out) in _MODEL_PRICING.items():
        if base.startswith(prefix):
            return (in_tok * p_in + out_tok * p_out) * markup / 1_000_000
    return 0.0


def _record_tokens(in_tok: int, out_tok: int, model: str,
                   uid: str | None = None) -> None:
    """Records tokens and cost of a model call.

    uid: opaque user id (as in usage.jsonl). The name stays in
    users.json and is resolved only in the dashboard (admin view)."""
    global _token_in_total, _token_out_total, _token_cost_total
    cost = _cost_usd(in_tok, out_tok, model)
    _token_in_total  += in_tok
    _token_out_total += out_tok
    _token_cost_total += cost
    entry = {
        "ts":    now_local().isoformat(timespec="seconds"),
        "in":    in_tok,
        "out":   out_tok,
        "model": model,
        "cost":  round(cost, 6),
    }
    if uid:
        entry["uid"] = uid
    _token_history.append(entry)
    if len(_token_history) > _TOKEN_HISTORY_MAX:
        _token_history.pop(0)
    _save_stats()  # persist immediately: for streaming the tokens arrive after answer()'s _save_stats()


def _load_stats():
    global _query_count, _response_times, _query_freq, _hour_counts
    global _token_in_total, _token_out_total, _token_cost_total, _token_history
    if not _STATS_FILE.exists():
        return
    try:
        with open(_STATS_FILE, encoding="utf-8") as f:
            d = _json.load(f)
        _query_count    = d.get("query_count", 0)
        _response_times = d.get("response_times", [])[-100:]
        _query_freq     = _Counter(d.get("query_freq", {}))
        now = _time.time()   # questions saved before the dates existed start their retention now
        _query_seen.update({k: d.get("query_seen", {}).get(k, now) for k in _query_freq})
        hc = d.get("hour_counts", [0] * 24)
        _hour_counts    = (hc + [0] * 24)[:24]
        _token_in_total   = d.get("token_in_total", 0)
        _token_out_total  = d.get("token_out_total", 0)
        _token_cost_total = d.get("token_cost_total", 0.0)
        _token_history    = d.get("token_history", [])[-_TOKEN_HISTORY_MAX:]
    except (OSError, ValueError, TypeError, AttributeError) as e:
        log.warning(f"Could not load stats: {e}")
        return
    _expire_stats()


def expire_and_save_stats() -> None:
    """Applies RETENTION_STATS_DAYS and writes stats.json: called at startup and every few
    hours, so the data expire also when nobody is asking questions."""
    _expire_stats()
    _save_stats()


def _expire_stats():
    """Drops the questions and the per-user token records older than RETENTION_STATS_DAYS
    (stats.json keeps the text of the most frequent questions and the user ids)."""
    if RETENTION_STATS_DAYS <= 0:
        return
    limit = _time.time() - RETENTION_STATS_DAYS * 86400
    for key in [k for k in _query_freq if _query_seen.get(k, limit + 1) < limit]:
        del _query_freq[key]
        _query_seen.pop(key, None)
    cutoff = (now_local() - _timedelta(days=RETENTION_STATS_DAYS)).isoformat(timespec="seconds")
    _token_history[:] = [e for e in _token_history if str(e.get("ts", "")) >= cutoff]


_stats_write_lock = threading.Lock()
_stats_seq = 0


def _save_stats():
    """Snapshot of the statistics, written to stats.json. On the event loop the write (a temporary
    file, fsync, rename) goes to a worker thread, so a question does not wait for the disk; a write
    that a newer snapshot has overtaken is skipped, so the file never goes back in time."""
    global _stats_seq
    _expire_stats()
    try:
        text = _json.dumps({
                "query_count":      _query_count,
                "response_times":   _response_times[-100:],
                "query_freq":       dict(_query_freq.most_common(100)),
                "query_seen":       {k: _query_seen[k] for k in dict(_query_freq.most_common(100)) if k in _query_seen},
                "hour_counts":      _hour_counts,
                "token_in_total":   _token_in_total,
                "token_out_total":  _token_out_total,
                "token_cost_total": _token_cost_total,
                "token_history":    _token_history[-_TOKEN_HISTORY_MAX:],
            })
    except (TypeError, ValueError) as e:
        log.warning(f"Could not save stats: {e}")
        return
    _stats_seq += 1
    seq = _stats_seq
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _write_stats(text, seq)   # scripts, tests, shutdown: synchronous
        return
    loop.run_in_executor(None, _write_stats, text, seq)


def _write_stats(text: str, seq: int) -> None:
    with _stats_write_lock:
        if seq != _stats_seq:
            return   # a newer snapshot follows
        try:
            _STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(_STATS_FILE, text)
        except OSError as e:
            log.warning(f"Could not save stats: {e}")


_load_stats()


def get_query_count() -> int:
    return _query_count


def get_activity_stats() -> dict:
    _expire_stats()
    avg_ms = int(sum(_response_times) / len(_response_times) * 1000) if _response_times else None
    top_q = [(q, c) for q, c in _query_freq.most_common(5)]
    n = len(_token_history)
    avg_in  = int(_token_in_total  / n) if n else None
    avg_out = int(_token_out_total / n) if n else None
    return {
        "avg_response_ms":  avg_ms,
        "top_queries":      top_q,
        "hour_counts":      _hour_counts,
        "token_in_total":   _token_in_total,
        "token_out_total":  _token_out_total,
        "token_cost_total": round(_token_cost_total, 4),
        "token_avg_in":     avg_in,
        "token_avg_out":    avg_out,
        "token_history":    _token_history[-20:],
    }


_CACHE_TTL = 6 * 3600   # seconds a cached answer is reused; also dropped when the date changes


def _cache_key(query: str) -> str:
    return _hashlib.sha256(query.lower().strip().encode()).hexdigest()


def _freq_key(query: str) -> str:
    """Form of the question in the most-frequent counter (stats.json)."""
    return re.sub(r"\s+", " ", query.strip().lower().strip("?! "))


def forget_queries(queries: list[str]) -> int:
    """Removes from the process memory the questions deleted on request
    (POST /usage/forget): the most-frequent-questions counter, which ends up in
    stats.json, and the answer cache. Returns how many counter entries were
    touched."""
    touched = 0
    for q in queries:
        if not (q or "").strip():
            continue
        key = _freq_key(q)
        if _query_freq.get(key, 0) > 0:
            _query_freq[key] -= 1
            if _query_freq[key] <= 0:
                del _query_freq[key]
                _query_seen.pop(key, None)
            touched += 1
        _response_cache.pop(_cache_key(q.strip()), None)
    if touched:
        _save_stats()
    return touched


def forget_usage_of(uids: set[str]) -> int:
    """Removes the usage records of these users (token_history in stats.json), when all their
    questions are deleted. Records of other users are kept. Returns how many were removed."""
    before = len(_token_history)
    _token_history[:] = [e for e in _token_history if e.get("uid") not in uids]
    removed = before - len(_token_history)
    if removed:
        _save_stats()
    return removed


def clear_response_cache() -> None:
    """Forgets the cached answers: they may cite documents the new index no longer has."""
    _response_cache.clear()


_cache_facts_mtime: list = [None]   # modification time of the dynamic facts file the cached answers were written with


def _drop_cache_if_facts_changed() -> None:
    """A dynamic fact changes during the day (an alert is published, a call opens): an answer cached
    before the change would repeat for hours what was true then («no alert for today»)."""
    _dynamic_known_facts()
    if _DYNAMIC_FACTS["mtime"] != _cache_facts_mtime[0]:
        _cache_facts_mtime[0] = _DYNAMIC_FACTS["mtime"]
        _response_cache.clear()


def _cache_get(query: str):
    _drop_cache_if_facts_changed()
    key = _cache_key(query)
    entry = _response_cache.get(key)
    if entry is None:
        return None
    stored_at, day, value = entry
    # the system prompt carries today's date: an answer from yesterday may be wrong today
    if _time.time() - stored_at > _CACHE_TTL or day != now_local().date().isoformat():
        del _response_cache[key]
        return None
    _response_cache.move_to_end(key)
    return value


def _cache_set(query: str, value):
    _drop_cache_if_facts_changed()
    key = _cache_key(query)
    _response_cache[key] = (_time.time(), now_local().date().isoformat(), value)
    _response_cache.move_to_end(key)
    if len(_response_cache) > _CACHE_MAX:
        _response_cache.popitem(last=False)


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

async def answer(
    query: str,
    stream: bool = False,
    history: list[dict] | None = None,
    uid: str | None = None,
    rid: str | None = None,
):
    """
    Answers a question using RAG.

    If stream=False: returns a dict with the answer, the sources it cites (see shown_sources()) and
    "retrieved", the sources of every passage given to the model (for the answers log).
    If stream=True: returns (AsyncGenerator[str], sources, answer language, link hosts); the sources
    are those of every passage, with internal fields: pass them through shown_sources() with the
    text of the answer before showing them.
    Link hosts: the hosts the answer may link to (see link_hosts()); the widget shows no link to any other.

    history: list of {"role": "user"|"assistant", "content": str}
             to keep the conversational context (max 3 turns).
    uid:     opaque id of the authenticated user, recorded in the token/cost
             history (admin dashboard).
    rid:     question identifier (see api/datalog.py). The API log
             reports only this, never the question text.
    """
    global _query_count
    query = query.strip()
    if not query:
        raise ValueError("Query vuota")
    _query_count += 1
    _hour_counts[now_local().hour] += 1
    log_rid = rid or "-"

    # Greetings, thanks, compliments and insults: fixed answer, without
    # search or model, kept out of the gaps and the most frequent questions.
    small = smalltalk.classify(query)
    if small:
        kind, language = small
        log.info("Question %s: message without a question (%s), fixed reply", log_rid, kind)
        text = smalltalk.reply(kind, language)
        _save_stats()
        if stream:
            async def _fixed_gen():
                yield text
            return _fixed_gen(), [], language, []
        return {"answer": text, "sources": [], "language": language, "link_hosts": []}

    _query_freq[_freq_key(query)] += 1
    _query_seen[_freq_key(query)] = _time.time()

    # Cache only for queries without history (stateless conversations)
    use_cache = not history and not stream
    if use_cache:
        cached = _cache_get(query)
        if cached:
            log.info("Question %s: answer served from cache", log_rid)
            return cached

    language = detect_language(query, history)
    # In turns after the first, retrieval uses the standalone question
    # (the dialogue topic), not just the follow-up text.
    retrieval_query = await contextualize_query(query, history, uid=uid)
    if retrieval_query != query:
        log.info("Question %s rewritten for retrieval (%d -> %d characters)",
                 log_rid, len(query), len(retrieval_query))
    # The query embedding is a blocking call to Ollama: a worker thread, at most a few at a time
    async with _retrieval_slots:
        chunks, searched = await asyncio.to_thread(_retrieve_spelled, retrieval_query, cited_links(history))
    if searched != retrieval_query:
        log.info("Question %s: nothing found, searched again with misspelled words corrected (%d passages)",
                 log_rid, len(chunks))
    # links written in the passages that lead to a removed page: the answer must not offer them
    chunks = await linkcheck.without_dead_links(chunks)
    context = build_context_block(chunks)
    messages = build_prompt(query, context, language, history=history,
                            topic_query=retrieval_query)

    # Hide the source URL on migrated domains: the link would be dead, so
    # the source is shown by title only (empty url). "known", "links" (the pages linked from the
    # passages) and "act" (the act the source is, «Delibera n. 147 del 12/10/2026») are internal:
    # shown_sources() uses them to keep only the cited sources, then drops them.
    unique_sources: list[dict] = []
    by_key: dict[str, dict] = {}
    for c in chunks:
        url = "" if is_migrated_source(c.get("source", "")) else c.get("source", "")
        title = c.get("display_title") or c["title"]
        # Dedup by URL when present; by title when the link is hidden —
        # "title-only" documents have an empty url and must not be collapsed into one.
        # The same file with and without www. (or http/https) counts once.
        key = url_key(url) if url else f"title::{title}"
        links = _links_in(c.get("text", ""))
        act = c.get("act", "") if is_act_label(c.get("act", "")) else ""
        if key in by_key:
            by_key[key]["links"] = sorted(set(by_key[key]["links"]) | links)
            by_key[key]["act"] = by_key[key]["act"] or act
            continue
        by_key[key] = {"title": title, "url": url, "score": c["score"],
                       "known": bool(c.get("known")), "links": sorted(links), "act": act}
        unique_sources.append(by_key[key])
    # What was retrieved, kept in the answers log: the shown sources alone do not tell why an answer went wrong
    retrieved = [{"title": s["title"], "url": s["url"]} for s in unique_sources]

    # Only the identifier: the text stays in the data/ files, which have an
    # expiry and can be cleaned on request (the API log cannot).
    log.info("Question %s | %d characters | lang=%s | chunks=%d | provider=%s",
             log_rid, len(query), language, len(chunks), LLM_PROVIDER)

    if len(chunks) == 0:
        # the question as typed (masked), never the rewritten one: that carries the previous turns
        await asyncio.to_thread(_log_gap, query, 0, rid=rid, rewritten=retrieval_query != query)
    else:
        # "Weak" retrieval: chunks found but even the best is below the
        # confidence threshold (often documents that are only thematically close).
        # Track them to surface content gaps that would otherwise be invisible.
        top_score = max(c.get("score", 0.0) for c in chunks)
        if top_score < RETRIEVAL_CONFIDENCE:
            await asyncio.to_thread(_log_gap, query, len(chunks), weak=True, rid=rid,
                                    rewritten=retrieval_query != query)

    hosts = link_hosts(messages, query, chunks)

    if not chunks:
        # Nothing found: no model call, in either mode. The bot is not a general assistant, and
        # a request that has nothing to do with the site (draft an official act, ignore the rules...)
        # must not be answered at the organisation's expense.
        office_hint = suggest_office(searched)
        fallback = (
            "Non ho trovato informazioni specifiche su questo argomento "
            "nella base di conoscenza."
        )
        if office_hint:
            fallback += f"\n\n{office_hint}"
        _save_stats()
        if stream:
            async def _no_context_gen():
                yield fallback

            return _no_context_gen(), unique_sources, language, hosts
        return {"answer": fallback, "sources": [], "retrieved": [], "language": language, "link_hosts": hosts}

    phones = phone_digits_given(messages, chunks)
    # The same messages also go, in the background, to the model under comparison, if one is set
    # (api/shadow.py); the user gets the answer below and never waits for the other.
    shadow.start(rid, uid, messages, guard=lambda text: guard_phones(text, phones, language))
    primary_model = _ANSWER_MODEL if _USES_CLAUDE else OPENAI_MODEL if _USES_OPENAI else OLLAMA_MODEL
    if stream:
        if _USES_CLAUDE:
            gen = stream_claude(messages, uid=uid)
        elif _USES_OPENAI:
            gen = stream_openai(messages, uid=uid)
        else:
            gen = stream_ollama(messages)
        _save_stats()
        gen = shadow.timed(gen, rid, uid, primary_model)
        return guard_phones_stream(gen, phones, language), unique_sources, language, hosts

    else:
        _t0 = _time.monotonic()
        if _USES_CLAUDE:
            text = await generate_claude(messages, uid=uid)
        elif _USES_OPENAI:
            text = await generate_openai(messages, uid=uid)
        else:
            text = await generate_ollama(messages)
        text = guard_phones(text, phones, language)
        await asyncio.to_thread(shadow.note_primary, rid, uid, primary_model,
                                int((_time.monotonic() - _t0) * 1000))
        _response_times.append(_time.monotonic() - _t0)
        if len(_response_times) > 100:
            _response_times.pop(0)

        result = {"answer": text, "sources": shown_sources(text, unique_sources), "retrieved": retrieved,
                  "language": language, "link_hosts": hosts}
        if use_cache:
            _cache_set(query, result)
        _save_stats()
        return result
