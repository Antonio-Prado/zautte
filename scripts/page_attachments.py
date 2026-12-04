"""
Builds data/crawl_cache/page_attachments.json (page → PDFs it links) without a full crawl.

The crawler writes that file at every run; this script fills it at once for the pages already in
the crawl index (data/crawl_cache/index.json), reading each page again and collecting its PDF links
with the crawler's own rules. Nothing is downloaded but the pages, nothing is indexed. The search
reads the file after a reload of the API (POST /admin/reload) or a restart.

The pages are asked for at the pace of the crawler: CRAWL_HOST_INTERVAL seconds between two requests
to the same site. A page the site refuses (429, 5xx) is not asked again, it keeps the list it had,
and the script waits what the site says before the next one; after CRAWL_HOST_MAX_FAILURES refusals
in a row that site is left alone for the rest of the run.

Run as root or as the sync account, under the lock of the syncs:
    LOCK=/var/db/zautte-sync/sync.lock; [ -d /var/db/zautte-sync ] || LOCK=/var/run/chatbot-sync.lock
    lockf -t 0 $LOCK venv/bin/python -m scripts.page_attachments [--limit N] [--match TEXT]
"""
import argparse
import json
import logging
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.privdrop import drop_to_sync_user

drop_to_sync_user()   # as root: become the sync account before config.settings reads .env

from config.settings import (
    CRAWL_ALLOWED_DOMAINS,
    CRAWL_CACHE_DIR,
    CRAWL_HOST_INTERVAL,
    CRAWL_HOST_MAX_FAILURES,
)
from crawler.crawler import RETRY_STATUSES, extract_pdf_links, retry_wait, save_page_attachments
from crawler.netpolicy import get_limited

log = logging.getLogger(__name__)


def read_pages(pages: list[str], get, clock=time.monotonic, sleep=time.sleep
               ) -> tuple[dict[str, list[str]], int]:
    """The PDFs each page links, and how many pages were not read. `get(url)` returns the response. One request per site every CRAWL_HOST_INTERVAL seconds; a refusal is not
    tried again and, repeated CRAWL_HOST_MAX_FAILURES times in a row, ends the reading of that site."""
    pdfs: dict[str, list[str]] = {}
    last: dict[str, float] = {}       # site → when its previous request started
    refused: dict[str, int] = {}      # site → refusals in a row
    failed = 0
    for i, url in enumerate(pages, 1):
        host = urlparse(url).netloc.lower()
        if refused.get(host, 0) >= CRAWL_HOST_MAX_FAILURES:
            failed += 1
            continue
        if host in last:
            pause = last[host] + CRAWL_HOST_INTERVAL - clock()
            if pause > 0:
                sleep(pause)
        last[host] = clock()
        try:
            resp = get(url)
            if resp.status_code in RETRY_STATUSES:
                refused[host] = refused.get(host, 0) + 1
                failed += 1
                log.warning(f"{url}: HTTP {resp.status_code}, page left as it was")
                sleep(retry_wait(resp, refused[host]))
                continue
            refused[host] = 0
            if resp.status_code < 400 and "text/html" in resp.headers.get("content-type", ""):
                pdfs[url] = [pdf for pdf, _ in extract_pdf_links(resp.text, url)]
            else:
                failed += 1
        except (httpx.HTTPError, ValueError) as e:
            log.debug(f"{url}: {e}")
            failed += 1
        if i % 200 == 0:
            log.info(f"{i}/{len(pages)} pages read")
    for host, n in refused.items():
        if n >= CRAWL_HOST_MAX_FAILURES:
            log.warning(f"{host}: refused {n} requests in a row, its other pages were not asked for")
    return pdfs, failed


def main() -> int:
    ap = argparse.ArgumentParser(description="Page → PDFs it links, for the pages already crawled")
    ap.add_argument("--limit", type=int, default=0, help="read only the first N pages (a test)")
    ap.add_argument("--match", default="", help="read only the pages whose address contains this text")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    index = json.loads((CRAWL_CACHE_DIR / "index.json").read_text(encoding="utf-8"))
    pages = [p["url"] for p in index.get("pages", []) if p.get("url") and args.match in p["url"]]
    if args.limit:
        pages = pages[:args.limit]
    headers = {"User-Agent": "Mozilla/5.0 (compatible; Zautte/1.0)"}
    with httpx.Client(headers=headers, follow_redirects=False, timeout=30.0, trust_env=False) as client:
        pdfs, failed = read_pages(pages, lambda url: get_limited(client, url, CRAWL_ALLOWED_DOMAINS))
    total = save_page_attachments(pdfs)
    with_pdfs = sum(1 for v in pdfs.values() if v)
    log.info(f"{len(pdfs)} pages read ({failed} not read), {with_pdfs} with PDFs; "
             f"{total} pages with attachments in the file")
    return 0


if __name__ == "__main__":
    sys.exit(main())
