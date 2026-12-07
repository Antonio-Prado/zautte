"""
Asynchronous crawler for static websites and CMSs.
Downloads HTML pages and PDF documents, saving the results in data/crawl_cache/.

Supports two modes:
  - Full (default): rescans the whole site
  - Incremental (--incremental): downloads only pages changed since the last scan
"""

import argparse
import asyncio
import hashlib
import json
import logging
import re
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl, urldefrag, urlencode, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).parent.parent))
from config.settings import (
    CRAWL_ALLOWED_DOMAINS,
    CRAWL_CACHE_DIR,
    CRAWL_DELAY_SECONDS,
    CRAWL_DOMAIN_MAX_PATH_DEPTH,
    CRAWL_EXCLUDE_PATTERNS,
    CRAWL_EXTRA_START_URLS,
    CRAWL_FAILURE_TOLERANCE,
    CRAWL_HOST_INTERVAL,
    CRAWL_HOST_MAX_FAILURES,
    CRAWL_MAX_PAGES,
    CRAWL_MAX_PATH_DEPTH,
    CRAWL_MAX_QUERY_VARIANTS,
    CRAWL_PAGE_ALIASES,
    CRAWL_PDF_EXCLUDE_PATTERNS,
    CRAWL_REMOVE_MAX_SHARE,
    CRAWL_RETRIES,
    CRAWL_RETRY_MAX_WAIT,
    CRAWL_SECTION_RULES,
    CRAWL_URL_ALIASES,
    DOCUMENTS_DIR,
    NEWS_SOURCES,
    SECTION_DEFAULT,
    SITE_URL,
)
from crawler.netpolicy import NotAllowed, TooLarge, get_limited_async, guard_async, url_allowed
from crawler.state import CrawlState, content_hash, write_json_atomic
from indexer.titles import LINK_TEXTS_FILE, PAGE_ATTACHMENTS_FILE, best_link_text

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger(__name__)


def url_to_filename(url: str) -> str:
    """Cache file name of a URL: the start of its path and 96 bits of its SHA-256 (until 0.7.23 it
    was 48 bits of MD5: the files saved that way are replaced when the URL is saved again)."""
    h = hashlib.sha256(url.encode()).hexdigest()[:24]
    path = urlparse(url).path.strip("/").replace("/", "_")[:60]
    return f"{path}_{h}" if path else h


def legacy_filename(url: str) -> str:
    """The name url_to_filename gave before 0.7.23 (48 bits of MD5)."""
    h = hashlib.md5(url.encode()).hexdigest()[:12]
    path = urlparse(url).path.strip("/").replace("/", "_")[:60]
    return f"{path}_{h}" if path else h


PDF_MAGIC = b"%PDF"


def _is_pdf_file(path: Path) -> bool:
    """True if the file exists and starts with the PDF header."""
    try:
        with open(path, "rb") as f:
            return f.read(4) == PDF_MAGIC
    except OSError:
        return False


def _pdf_response_ok(resp: httpx.Response) -> bool:
    """A response is a PDF only if it is 200 and the body starts with %PDF: servers
    may answer 200 with an HTML error page, which used to be saved
    as .pdf and made extraction fail on every sync."""
    return resp.status_code == 200 and resp.content[:4] == PDF_MAGIC


def _describe(resp: httpx.Response) -> str:
    """Summary of an anomalous response for the logs: status, content-type, text."""
    ct = resp.headers.get("content-type", "?")
    snippet = re.sub(r"<[^>]+>", " ", resp.text[:400])
    snippet = re.sub(r"\s+", " ", snippet).strip()[:80]
    return f"HTTP {resp.status_code}, {ct}, '{snippet}'"


# Answers that say "not now", not "not here": tried again, and never taken as a removed page
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
GONE_STATUSES = frozenset({404, 410})


class HostPacer:
    """At least `interval` seconds between two requests to the same host, counted from the start of
    the previous one: the pause no longer depends on what the crawl loop does after an answer. The
    pause at the end of the loop was skipped by every `continue` (an error, an unchanged page), and
    after the first 429 of the Comune's site the requests left every 125 ms: 233 in a minute, all
    refused (1/12/2026). A 429 doubles the interval of that host, up to 10 s."""

    MAX_INTERVAL = 10.0

    def __init__(self, interval: float = CRAWL_HOST_INTERVAL, clock=time.monotonic, sleep=asyncio.sleep):
        self.interval = max(0.0, interval)
        self._clock, self._sleep = clock, sleep
        self._last: dict[str, float] = {}
        self._intervals: dict[str, float] = {}
        self._failures: dict[str, int] = {}

    def interval_of(self, host: str) -> float:
        return self._intervals.get(host, self.interval)

    async def wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            pause = last + self.interval_of(host) - self._clock()
            if pause > 0:
                await self._sleep(pause)
        self._last[host] = self._clock()

    def slow_down(self, host: str) -> None:
        self._intervals[host] = min(max(self.interval_of(host) * 2, 2.0), self.MAX_INTERVAL)

    def failed(self, host: str) -> None:
        """A request to `host` failed after the retries."""
        self._failures[host] = self._failures.get(host, 0) + 1

    def answered(self, host: str) -> None:
        self._failures[host] = 0

    def down(self, host: str) -> bool:
        """`host` failed CRAWL_HOST_MAX_FAILURES times in a row: not asked again in this crawl."""
        return self._failures.get(host, 0) >= CRAWL_HOST_MAX_FAILURES


class HostDown(httpx.RequestError):
    """A host that kept failing: the request is not made (it counts as failed)."""


# Downloads the crawler itself refuses although the site answered: a file over the size limit, a
# redirect to an address outside the allowed domains (a SPID login). They are not failures of the
# site: they neither count towards CRAWL_HOST_MAX_FAILURES nor make the crawl keep the pages it did
# not reach. On 7/12/2026 five archives over 100 MB in a row, served normally, made the crawl stop
# asking the site of the attachments: 1,134 of them were not read again that week.
OUR_REFUSALS = (TooLarge, NotAllowed)


def retry_wait(resp: httpx.Response, attempt: int) -> float:
    """Seconds before trying again: the Retry-After the site gives (in seconds), else 30 s per
    attempt; at most CRAWL_RETRY_MAX_WAIT."""
    value = (resp.headers.get("retry-after") or "").strip()
    wait = float(value) if value.isdigit() else 30.0 * attempt
    return min(max(wait, 1.0), CRAWL_RETRY_MAX_WAIT)


async def _get(client: httpx.AsyncClient, url: str, pacer: HostPacer | None = None,
               sleep=asyncio.sleep) -> httpx.Response:
    """GET without cookies, paced per host, with the answers of RETRY_STATUSES tried again.
    The httpx client keeps cookies between requests; on
    a tourism subdomain the WordPress Post Views Counter plugin adds every
    visited post to the pvc_visits cookie, and after ~1,650 pages the header exceeds
    the Apache limit (8 KB): from then on every request to the site, PDFs included,
    got 400 Bad Request. No crawled page requires cookies."""
    host = urlparse(url).hostname or ""
    if pacer is not None and pacer.down(host):
        raise HostDown(f"{host} kept failing: not asked again in this crawl", request=httpx.Request("GET", url))
    attempt = 0
    while True:
        if pacer is not None:
            await pacer.wait(host)
        client.cookies.clear()
        try:
            resp = await get_limited_async(client, url, CRAWL_ALLOWED_DOMAINS)
        except OUR_REFUSALS:
            raise   # the site answered: not one of its failures (see OUR_REFUSALS)
        except httpx.RequestError:
            if pacer is not None:
                pacer.failed(host)
            raise
        if resp.status_code not in RETRY_STATUSES or attempt >= CRAWL_RETRIES:
            if pacer is not None:
                (pacer.failed if resp.status_code in RETRY_STATUSES else pacer.answered)(host)
            return resp
        attempt += 1
        if resp.status_code == 429 and pacer is not None:
            pacer.slow_down(host)
        wait = retry_wait(resp, attempt)
        log.warning(f"  HTTP {resp.status_code}: {url} — attempt {attempt}/{CRAWL_RETRIES} in {wait:.0f} s")
        await sleep(wait)


def removal_plan(unreached: list[str], gone: set[str], failed: int, known: int,
                 requests: int = 0) -> tuple[list[str], str]:
    """Which known URLs the crawl removes, and why the others stay.

    unreached: known URLs the crawl did not visit; gone: URLs that answered 404 or 410; failed: how
    many requests ended in a 429, a 5xx or a network error after the retries; known: how many URLs
    the state knew; requests: how many requests the crawl made. A URL the site says is gone is removed.
    An unreached URL is removed only when (almost) no request failed, at most CRAWL_FAILURE_TOLERANCE
    or 0.5% of the requests: a page that answers 429 hides every link under it, and on 30/11/2026 and
    1/12/2026 the pages behind it were removed as if deleted from the site. Never more than
    CRAWL_REMOVE_MAX_SHARE of the known URLs (at least 50)."""
    healthy = failed <= max(CRAWL_FAILURE_TOLERANCE, int(requests * 0.005))
    candidates = sorted(set(unreached) | gone) if healthy else sorted(gone)
    note = "" if healthy else (f"{failed} requests failed: {len(set(unreached) - gone)} URLs not reached "
                               f"are kept")
    limit = max(50, int(known * CRAWL_REMOVE_MAX_SHARE))
    if len(candidates) > limit:
        return [], f"{len(candidates)} URLs to remove, more than {limit}: none removed, check the site"
    return candidates, note


# The pages of the news site (the Bulletin) are indexed by scripts/news_sync.py, with the text of the
# API, the date and origin=news, which the syncs keep: the crawler follows their links but does not
# index them, or its copy (menus and related articles included, no origin) would replace theirs.
_NEWS_HOST = urlparse(NEWS_SOURCES.get("wordpress_api", "")).hostname or ""


def indexed_by_news_sync(url: str) -> bool:
    return bool(_NEWS_HOST) and urlparse(url).hostname == _NEWS_HOST


def pdf_excluded(url: str) -> bool:
    """True for a PDF the installation does not want (CRAWL_PDF_EXCLUDE_PATTERNS). Until 0.64.3 the
    patterns only kept the PDF out of the page → attachments list: a link to it was still followed
    like any other and the file indexed as a direct PDF (the office-hours prospectus, 7/12/2026)."""
    return any(pat in url for pat in CRAWL_PDF_EXCLUDE_PATTERNS)


def should_skip(url: str) -> bool:
    parsed = urlparse(url)

    # Non-HTTP protocols (webcal, ftp, etc.)
    if parsed.scheme not in ("http", "https"):
        return True

    # Protocol, credentials in the address (e.g. http://utente@dominio.it), IP literals,
    # ports and domain: one policy for pages, PDFs and the news sync (crawler/netpolicy.py)
    if not url_allowed(url, CRAWL_ALLOWED_DOMAINS):
        return True

    # Excluded patterns (extensions, forbidden paths, PHP scripts, etc.)
    full = parsed.path + ("?" + parsed.query if parsed.query else "")
    if any(pat in full for pat in CRAWL_EXCLUDE_PATTERNS):
        return True

    # A link to an excluded PDF is not followed either (see pdf_excluded())
    if parsed.path.lower().endswith(".pdf") and pdf_excluded(url):
        return True

    # Maximum path depth: prevents explosion on sites with
    # cumulative navigation.
    # The per-domain limit (stricter) takes priority over the global one.
    segments = [s for s in parsed.path.split("/") if s]
    domain_key = next(
        (k for k in CRAWL_DOMAIN_MAX_PATH_DEPTH if k in parsed.netloc), None
    )
    max_depth = CRAWL_DOMAIN_MAX_PATH_DEPTH[domain_key] if domain_key else CRAWL_MAX_PATH_DEPTH
    if len(segments) > max_depth:
        return True

    # Loop detector: if a non-numeric segment appears more than once in the path,
    # the CMS is likely accumulating breadcrumbs → discard the URL.
    non_numeric = [s for s in segments if not s.isdigit()]
    return len(non_numeric) != len(set(non_numeric))


def canonical_url(url: str) -> str:
    """Rewrite URLs of alias hosts (CRAWL_URL_ALIASES) onto the canonical host: the same
    attachment served by the organisation's site, an external portal and an S3 bucket becomes a
    single URL, so it is downloaded and indexed only once. Then the forms of one page
    (CRAWL_PAGE_ALIASES: with and without www., under /index.php/, with parameters that do not change
    the page) become one: on the pilot's site each page was indexed under up to six addresses."""
    if not CRAWL_URL_ALIASES and not CRAWL_PAGE_ALIASES:
        return url
    parsed = urlparse(url)
    for alias in CRAWL_URL_ALIASES:
        if (parsed.netloc in alias.get("hosts", [])
                and parsed.path.startswith(alias.get("path_prefix", "/"))):
            return parsed._replace(scheme="https", netloc=alias["canonical_host"]).geturl()
    for rule in CRAWL_PAGE_ALIASES:
        if parsed.netloc not in rule.get("hosts", []):
            continue
        if rule.get("canonical_host"):
            parsed = parsed._replace(scheme="https", netloc=rule["canonical_host"])
        prefix = rule.get("strip_path_prefix", "").rstrip("/")
        if prefix and parsed.path.startswith(prefix + "/"):
            parsed = parsed._replace(path=parsed.path[len(prefix):])
        drop = set(rule.get("drop_query_params", []))
        if drop and parsed.query:
            kept = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k not in drop]
            parsed = parsed._replace(query=urlencode(kept))
        return parsed.geturl()
    return url


def extract_links(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    links = []
    for tag in soup.find_all("a", href=True):
        href = tag["href"].strip()
        if href.startswith(("mailto:", "tel:", "webcal:", "javascript:", "#")):
            continue
        absolute = urljoin(base_url, href)
        absolute, _ = urldefrag(absolute)
        absolute = canonical_url(absolute)
        if not should_skip(absolute):
            links.append(absolute)
    return links


def extract_pdf_links(html: str, base_url: str) -> list[tuple[str, str]]:
    """Links to PDFs on allowed domains, except those in CRAWL_PDF_EXCLUDE_PATTERNS:
    (URL, link text). The text is used to give the PDF a readable title; without
    text (image link) the title attribute is tried."""
    soup = BeautifulSoup(html, "lxml")
    pdfs = []
    for tag in soup.find_all("a", href=True):
        href = tag["href"].strip()
        if href.lower().endswith(".pdf"):
            absolute = canonical_url(urljoin(base_url, href))
            if url_allowed(absolute, CRAWL_ALLOWED_DOMAINS) and not pdf_excluded(absolute):
                text = tag.get_text(" ", strip=True) or (tag.get("title") or "").strip()
                pdfs.append((absolute, text))
    return pdfs


def save_page_attachments(observed: dict[str, list[str]]) -> int:
    """Update data/crawl_cache/page_attachments.json (page URL → PDFs it links): the pages read in
    this crawl get their current list (none: removed), the others keep theirs. Returns the pages
    with attachments."""
    path = CRAWL_CACHE_DIR / PAGE_ATTACHMENTS_FILE
    try:
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        log.warning(f"{path} unreadable: rewriting it from scratch")
        saved = {}
    for page, pdfs in observed.items():
        if pdfs:
            saved[page] = list(dict.fromkeys(pdfs))
        else:
            saved.pop(page, None)
    write_json_atomic(path, saved, indent=1)
    return len(saved)


def save_link_texts(observed: dict[str, list[str]]) -> int:
    """Update data/crawl_cache/pdf_link_texts.json (PDF URL → most descriptive link
    text). PDFs not seen in this crawl keep their previous text."""
    path = CRAWL_CACHE_DIR / LINK_TEXTS_FILE
    try:
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        log.warning(f"{path} unreadable: rewriting it from scratch")
        saved = {}
    updated = 0
    for url, texts in observed.items():
        best = best_link_text(texts)
        if best and saved.get(url) != best:
            saved[url] = best
            updated += 1
    write_json_atomic(path, saved, indent=1)
    return updated


# Inline formatting must not break a sentence into lines: get_text() with a separator puts
# the text of <strong>Non</strong> on a line of its own, and the line filter below drops it as
# noise (shorter than 4 characters), so a negation disappeared from the index. These tags are
# unwrapped before the extraction, so their text stays in the sentence.
_INLINE_TAGS = ("a", "abbr", "b", "em", "i", "mark", "small", "span", "strong", "sub", "sup", "u")


_NOISE_LINES = re.compile(
    r"^(vai alla pagina|leggi di più|leggi di piu|torna ai contenuti|"
    r"torna all'inizio|condividi|stampa|home|cerca|ricerca|accedi|"
    r"seguici su|newsletter|cookie|privacy policy|note legali|"
    r"tutti i servizi|tutti i documenti|tutte le news|"
    r"le indicazioni erano|ho avuto problemi|a volte le indicazioni|"
    r"capivo sempre|non ho avuto problemi|dove hai incontrato|"
    r"quali sono stati|altro|\d+/\d+)$",
    re.IGNORECASE
)


# Text that a visitor cannot see but the extraction would read: it could carry instructions
# for the model (indirect prompt injection). aria-hidden is not here on purpose: it hides
# a decorative element from screen readers, not from the eye.
_INVISIBLE_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|"
    # 0, 1px, 2px, 3px, or below 0.3 of any unit (.2em, 0.1rem…): unreadable
    r"font-size\s*:\s*(?:0(?![.\d])|[123]px|0?\.[0-2]\d*\s*[a-z%]*)|"
    r"opacity\s*:\s*(?:0(?![.\d])|0?\.[01]\d*)|"   # up to 0.19: not meant to be read
    r"(?:left|top|text-indent)\s*:\s*-\d{3,}|"
    r"clip(?:-path)?\s*:\s*(?:rect\(\s*[01]px|rect\(\s*0|inset\(\s*50%)|"   # also the 1px «sr-only» clip
    r"transform\s*:\s*[^;\"]*scale\(\s*0(?![.\d])|"
    r"(?:height|width)\s*:\s*0(?![.\d])[^\"]*overflow\s*:\s*hidden",
    re.IGNORECASE,
)
# Transparent text, unless painted by its background (gradient headings with background-clip: text
# are visible). Not background-color or border-color: those do not hide the text.
_TRANSPARENT_TEXT = re.compile(r"(?<![-\w])color\s*:\s*transparent", re.IGNORECASE)


def _hidden_style(style: str) -> bool:
    if _INVISIBLE_STYLE.search(style):
        return True
    return bool(_TRANSPARENT_TEXT.search(style)) and "background-clip" not in style.lower()
# Classes of the common frameworks that hide an element from the eye (screen-reader-only text included:
# it is navigation noise for the index, and as good a place as any to hide instructions)
_INVISIBLE_CLASS = re.compile(r"^(?:d-none|sr-only|visually-hidden|screen-reader-text|u-hidden|hidden)$", re.IGNORECASE)


def drop_invisible(soup: BeautifulSoup) -> None:
    # a <template> is never rendered: its content is markup kept for scripts
    for tag in soup.find_all("template"):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.decomposed:
            continue   # inside an element that was already removed
        classes = tag.get("class") or []
        if (tag.has_attr("hidden") or _hidden_style(tag.get("style") or "")
                or any(_INVISIBLE_CLASS.match(c) for c in classes)):
            tag.decompose()


def _variant_ok(link: str, variants: dict[tuple[str, str], int]) -> bool:
    """A calendar or a filter makes endless URLs that differ only in the query string: past
    CRAWL_MAX_QUERY_VARIANTS of one path the others are not followed."""
    parts = urlparse(link)
    if not parts.query:
        return True
    key = (parts.netloc, parts.path)
    variants[key] = variants.get(key, 0) + 1
    return variants[key] <= CRAWL_MAX_QUERY_VARIANTS


def clean_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    drop_invisible(soup)

    # Remove useless tags. <link> and <meta> have no text but may have an id: a stylesheet
    # <link id="main-styles-css"> was taken as the main element below, the text came out empty
    # and every page of the WordPress sites (turismo, bum) was dropped as too short.
    for tag in soup.find_all(["script", "style", "nav", "header", "footer",
                               "aside", "noscript", "iframe", "form", "link", "meta"]):
        tag.decompose()

    # Remove feedback/rating widgets
    for tag in soup.find_all(class_=re.compile(
        r"feedback|rating|survey|cookie|breadcrumb|pagination|share|social|"
        r"widget|banner|alert|modal|tooltip|dropdown|collapse", re.IGNORECASE
    )):
        tag.decompose()

    # The first candidate with some text: an empty element whose class only looks like content
    # (an icon <div class="tdb-main-sub-icon-fake">) emptied the page just the same
    candidates = (
        soup.find("main"),
        soup.find(id=re.compile(r"content|main|body", re.IGNORECASE)),
        soup.find(class_=re.compile(r"content|main|article", re.IGNORECASE)),
        soup.find("article"),
    )
    main = next((c for c in candidates if c is not None and c.get_text(strip=True)), soup.body)
    if main is None:
        return ""

    for tag in main.find_all(_INLINE_TAGS):
        tag.unwrap()
    main.smooth()   # joins the strings left side by side by unwrap into one
    text = main.get_text(separator="\n", strip=True).replace("\xa0", " ")

    # Filter noisy lines
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if len(line) < 4:
            continue
        if _NOISE_LINES.match(line):
            continue
        lines.append(line)

    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def extract_title(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    if soup.title:
        return soup.title.get_text(strip=True)
    h1 = soup.find("h1")
    return h1.get_text(strip=True) if h1 else ""


def extract_metadata(html: str, url: str) -> dict:
    """
    Extract additional metadata from the HTML page and the URL.

    Return a dict with:
      - category: content type (servizio, notizia, pagina, faq, documento)
      - section: subdomain/section of the site
      - date: publication/update date (if available)
      - service_status: "attivo" | "non attivo" | None (only for /services/)
    """
    soup = BeautifulSoup(html, "lxml")
    parsed = urlparse(url)
    path = parsed.path.lower()

    # --- Category from the URL pattern ---
    if "/services/" in path or "/service/" in path:
        category = "servizio"
    elif "/news/" in path or "/news-category/" in path or "/notizie/" in path:
        category = "notizia"
    elif "/faq" in path:
        category = "faq"
    elif "/public_documents/" in path or "/documents/" in path:
        category = "documento"
    elif "/topics/" in path:
        category = "argomento"
    else:
        category = "pagina"

    # --- Section from the domain ---
    netloc = parsed.netloc.lower()
    section = next((r["section"] for r in CRAWL_SECTION_RULES
                    if r.get("host_contains") and r["host_contains"] in netloc), SECTION_DEFAULT)

    # --- Publication/update date ---
    date = None
    for meta_name in ["article:modified_time", "article:published_time",
                       "date", "DC.date", "last-modified"]:
        tag = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if tag and tag.get("content"):
            date = tag["content"][:10]  # YYYY-MM-DD only
            break
    if not date:
        # Look in the <time> tag
        time_tag = soup.find("time", datetime=True)
        if time_tag:
            date = time_tag["datetime"][:10]

    # --- Service status (only for /services/ pages) ---
    service_status = None
    if category == "servizio":
        page_text = soup.get_text(" ", strip=True).lower()
        if "servizio attivo" in page_text:
            service_status = "attivo"
        elif "servizio non attivo" in page_text or "servizio sospeso" in page_text:
            service_status = "non attivo"

    result = {
        "category": category,
        "section": section,
    }
    if date:
        result["date"] = date
    if service_status:
        result["service_status"] = service_status

    return result


async def crawl(start_url: str = SITE_URL, incremental: bool = False) -> dict:
    """
    Crawl the site.

    incremental=True → skip pages whose content has not changed
                        since the last scan (hash comparison).
    Return a dict with 'pages' and 'pdfs', including unchanged results
    (needed to keep the index complete).
    """
    CRAWL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)
    pages_dir = CRAWL_CACHE_DIR / "pages"
    pages_dir.mkdir(exist_ok=True)

    state = CrawlState()
    state.reset_changed_flags()

    visited: set[str] = set()
    to_visit: list[str] = [start_url] + CRAWL_EXTRA_START_URLS
    queued: set[str] = set(to_visit)                 # O(1) test instead of a scan of the list
    variants: dict[tuple[str, str], int] = {}        # (host, path) -> query-string variants queued
    pdf_urls: set[str] = set()
    pdf_link_texts: dict[str, list[str]] = {}  # PDF URL → texts of the links that cite it
    page_pdfs: dict[str, list[str]] = {}       # page URL → PDFs it links (page_attachments.json)
    results_pages = []
    results_pdfs = []

    # In incremental mode we load the existing index as a base
    existing_index: dict = {"pages": [], "pdfs": []}
    index_path = CRAWL_CACHE_DIR / "index.json"
    if index_path.exists():
        # also in full mode: a known page the crawl could not reach is kept from here (see below)
        existing_index = json.loads(index_path.read_text(encoding="utf-8"))
    if incremental:
        # Pre-populate results with everything we already know
        results_pages = list(existing_index.get("pages", []))
        results_pdfs = list(existing_index.get("pdfs", []))
        log.info(
            f"Incremental mode — base: {len(results_pages)} pages, "
            f"{len(results_pdfs)} PDFs already indexed"
        )

    # PDFs already known but with a missing or invalid file (e.g. an HTML error page
    # saved in place of the PDF): dropped from the base so they get re-downloaded.
    if results_pdfs:
        valid_pdfs = [p for p in results_pdfs if _is_pdf_file(Path(p["file"]))]
        invalid = len(results_pdfs) - len(valid_pdfs)
        if invalid:
            log.warning(f"{invalid} known PDFs with a missing or invalid file: they will be downloaded again")
            results_pdfs = valid_pdfs

    known_page_urls = {p["url"] for p in results_pages}
    known_pdf_urls = {p["url"] for p in results_pdfs}

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (compatible; Zautte/1.0)"
        )
    }

    new_pages = 0
    updated_pages = 0
    skipped_pages = 0
    pacer = HostPacer()
    gone: set[str] = set()     # URLs the site says are gone (404, 410)
    failed = 0                 # requests that ended in a 429, a 5xx or a network error

    async with httpx.AsyncClient(
        headers=headers, follow_redirects=True, timeout=30.0, trust_env=False,
        event_hooks=guard_async(CRAWL_ALLOWED_DOMAINS),
    ) as client:

        while to_visit and (CRAWL_MAX_PAGES == 0 or len(visited) < CRAWL_MAX_PAGES):
            url = to_visit.pop(0)
            if url in visited:
                continue
            visited.add(url)

            try:
                limit_str = str(CRAWL_MAX_PAGES) if CRAWL_MAX_PAGES else "∞"
                log.info(f"[{len(visited)}/{limit_str}] {url}")
                resp = await _get(client, url, pacer)
                content_type = resp.headers.get("content-type", "")

                if resp.status_code >= 400:
                    # Error pages (404, 400, 503...) must not be indexed
                    # nor treated as content: they used to end up in the HTML parser.
                    log.warning(f"  HTTP error: {url} — {_describe(resp)}")
                    if resp.status_code in GONE_STATUSES:
                        gone.add(url)
                    elif resp.status_code in RETRY_STATUSES:
                        failed += 1
                    continue

                # --- HTML page ---
                if "text/html" in content_type:
                    raw_html = resp.text
                    page_hash = content_hash(raw_html)

                    # Always discover new links, even if the page has not changed
                    new_links = extract_links(raw_html, url)
                    for link in new_links:
                        if link in visited or link in queued:
                            continue
                        if not _variant_ok(link, variants):
                            continue
                        queued.add(link)
                        to_visit.append(link)
                    page_pdfs[url] = []
                    for pdf_url, link_text in extract_pdf_links(raw_html, url):
                        pdf_urls.add(pdf_url)
                        page_pdfs[url].append(pdf_url)
                        if link_text:
                            pdf_link_texts.setdefault(pdf_url, []).append(link_text)

                    if indexed_by_news_sync(url):
                        continue

                    # Skip if content unchanged (incremental mode only)
                    if incremental and not state.is_changed(url, page_hash):
                        log.debug("  Unchanged, skipping")
                        state.mark_unchanged(url)
                        skipped_pages += 1
                        continue

                    text = clean_text(raw_html)
                    title = extract_title(raw_html)
                    meta = extract_metadata(raw_html, url)

                    if len(text) < 100:
                        log.debug("  Text too short, skipping")
                        continue

                    fname = url_to_filename(url) + ".json"
                    fpath = pages_dir / fname
                    fpath.write_text(
                        json.dumps({"url": url, "title": title, "text": text, **meta},
                                   ensure_ascii=False),
                        encoding="utf-8"
                    )

                    page_entry = {"url": url, "title": title, "file": str(fpath), **meta}
                    state.update(url, page_hash, title, str(fpath))

                    if url in known_page_urls:
                        results_pages = [
                            page_entry if p["url"] == url else p
                            for p in results_pages
                        ]
                        updated_pages += 1
                        log.info(f"  UPDATED [{meta['category']}]: '{title}'")
                    else:
                        results_pages.append(page_entry)
                        known_page_urls.add(url)
                        new_pages += 1
                        log.info(f"  NEW [{meta['category']}]: '{title}' ({len(text)} chars)")

                # --- Direct PDF ---
                elif "application/pdf" in content_type:
                    if pdf_excluded(url):
                        log.info(f"  PDF excluded (pdf_exclude_patterns): {url}")
                        continue
                    if not _pdf_response_ok(resp):
                        log.warning(f"  Invalid PDF: {url} — {_describe(resp)}")
                        continue
                    pdf_hash = content_hash(resp.content)
                    if incremental and not state.is_changed(url, pdf_hash):
                        log.debug("  PDF unchanged, skipping")
                        state.mark_unchanged(url)
                        continue

                    fname = url_to_filename(url) + ".pdf"
                    fpath = DOCUMENTS_DIR / fname
                    fpath.write_bytes(resp.content)
                    state.update(url, pdf_hash, file=str(fpath))

                    pdf_entry = {"url": url, "file": str(fpath)}
                    if url in known_pdf_urls:
                        results_pdfs = [
                            pdf_entry if p["url"] == url else p
                            for p in results_pdfs
                        ]
                        log.info(f"  PDF UPDATED: {fname}")
                    else:
                        results_pdfs.append(pdf_entry)
                        known_pdf_urls.add(url)
                        log.info(f"  PDF NEW: {fname} ({len(resp.content)//1024} KB)")

            except httpx.RequestError as e:
                log.warning(f"  Network error: {url} — {e}")
                if not isinstance(e, OUR_REFUSALS):
                    failed += 1
            except Exception:
                log.exception(f"  Unexpected error: {url}")

            await asyncio.sleep(CRAWL_DELAY_SECONDS)

        # --- PDFs found in pages ---
        new_pdfs = pdf_urls - known_pdf_urls
        if new_pdfs:
            log.info(f"\nDownloading {len(new_pdfs)} new PDFs...")
        for pdf_url in new_pdfs:
            if pdf_url in visited:
                continue
            visited.add(pdf_url)
            try:
                resp = await _get(client, pdf_url, pacer)
                if not _pdf_response_ok(resp):
                    log.warning(f"  Invalid PDF: {pdf_url} — {_describe(resp)}")
                    if resp.status_code in GONE_STATUSES:
                        gone.add(pdf_url)
                    elif resp.status_code in RETRY_STATUSES:
                        failed += 1
                    continue
                # A PDF not in the index must always be saved and marked
                # changed, even if the state already knows its hash: otherwise
                # a PDF dropped from the index (corrupt file, removal) would stay
                # out forever. Reindexing it is cheap (per-chunk comparison).
                pdf_hash = content_hash(resp.content)
                fname = url_to_filename(pdf_url) + ".pdf"
                fpath = DOCUMENTS_DIR / fname
                fpath.write_bytes(resp.content)
                state.update(pdf_url, pdf_hash, file=str(fpath))
                results_pdfs.append({"url": pdf_url, "file": str(fpath)})
                log.info(f"  PDF: {fname} ({len(resp.content)//1024} KB)")
            except (httpx.HTTPError, OSError) as e:
                log.warning(f"  PDF error {pdf_url}: {e}")
                if not isinstance(e, OUR_REFUSALS):
                    failed += 1
            await asyncio.sleep(CRAWL_DELAY_SECONDS)

        # --- Remove pages that disappeared from the site ---
        # Already-known PDFs that are still linked are not re-downloaded in incremental mode,
        # but they are still on the site: without this line they were reported as removed and
        # re-downloaded as new the following week (109 «RIMOSSO» and 142 «nuovi» on 05/10/2026).
        visited |= pdf_urls & known_pdf_urls
        removed, note = removal_plan(state.get_removed_urls(visited), {u for u in gone if u in state},
                                     failed, state.stats()["total_tracked"], requests=len(visited))
        if note:
            log.warning(f"\n{note}")
        if removed:
            log.info(f"\n{len(removed)} URLs no longer found on the site:")
            drop = set(removed)
            for url in removed:
                log.info(f"  REMOVED: {url}")
                state.remove(url)
            results_pages = [p for p in results_pages if p["url"] not in drop]
            results_pdfs = [p for p in results_pdfs if p["url"] not in drop]
        if not incremental:
            # a full crawl starts from nothing: the known pages it could not reach and did not remove
            # come from the previous index, or the full sync would remove them from the store as gone
            have = {p["url"] for p in results_pages} | {p["url"] for p in results_pdfs}
            kept_pages = [p for p in existing_index.get("pages", [])
                          if p["url"] not in have and p["url"] in state and p.get("file") and Path(p["file"]).exists()]
            kept_pdfs = [p for p in existing_index.get("pdfs", [])
                         if p["url"] not in have and p["url"] in state and p.get("file") and _is_pdf_file(Path(p["file"]))]
            if kept_pages or kept_pdfs:
                log.warning(f"{len(kept_pages)} pages and {len(kept_pdfs)} PDFs not read in this crawl kept "
                            f"from the previous one")
                results_pages += kept_pages
                results_pdfs += kept_pdfs

    # Save state and index
    state.save()
    updated = save_link_texts(pdf_link_texts)
    log.info(f"PDF link texts: {len(pdf_link_texts)} PDFs cited, {updated} new or changed titles")
    log.info(f"Pages with attachments: {save_page_attachments(page_pdfs)}")
    index = {"pages": results_pages, "pdfs": results_pdfs}
    write_json_atomic(index_path, index, indent=2)   # a run cut short never leaves a truncated index
    n_old = state.delete_orphans()
    if n_old:
        log.info(f"{n_old} cache files under the old name removed")

    mode = "incrementale" if incremental else "completo"
    log.info(f"=== Crawl {mode} completed ===")
    log.info(f"Requests failed after the retries: {failed} | Gone (404, 410): {len(gone)}")
    if incremental:
        log.info(f"New: {new_pages} | Updated: {updated_pages} | Unchanged: {skipped_pages}")
    log.info(f"Index total: {len(results_pages)} pages, {len(results_pdfs)} PDFs")

    return index


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Crawler for the organisation's website")
    parser.add_argument("--incremental", action="store_true",
                        help="Download only the pages modified since the last crawl")
    args = parser.parse_args()
    asyncio.run(crawl(incremental=args.incremental))
