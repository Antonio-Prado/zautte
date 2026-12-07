"""A site that refuses requests (429, 5xx) must not make the crawl remove its pages. On 30/11/2026 and
1/12/2026 the Comune's site answered 429 to most requests: the pause between requests was skipped after
every error, the pages behind the refused ones were never reached, and the syncs removed 7,371 and
46,841 passages of pages still on line."""
import asyncio
import json

import httpx
import pytest

from crawler import crawler
from crawler import state as crawl_state
from scripts import sync

SITE = "https://www.example.org"


def _resp(url, status=200, html="", headers=None):
    h = {"content-type": "text/html; charset=utf-8", **(headers or {})}
    return httpx.Response(status, headers=h, text=html, request=httpx.Request("GET", url))


def _page(title, links=()):
    body = " ".join(f'<a href="{link}">{link}</a>' for link in links)
    return (f"<html><head><title>{title}</title></head><body><h1>{title}</h1>"
            f"<p>{'Testo della pagina ' * 12}</p>{body}</body></html>")


# --------------------------------------------------------------------------- pacing and retries

def test_the_pacer_spaces_requests_to_the_same_host_and_slows_down_on_429():
    now, slept = [0.0], []

    async def sleep(s):
        slept.append(round(s, 2))
        now[0] += s

    pacer = crawler.HostPacer(1.0, clock=lambda: now[0], sleep=sleep)

    async def run():
        await pacer.wait("a")          # first request: no wait
        await pacer.wait("b")          # another host: no wait
        now[0] += 0.25
        await pacer.wait("a")          # 0.25 s after the previous one: waits the rest of the second
        pacer.slow_down("a")
        await pacer.wait("a")
        pacer.slow_down("a")
        pacer.slow_down("a")
        pacer.slow_down("a")
    asyncio.run(run())
    assert slept == [0.75, 2.0]
    assert pacer.interval_of("a") == crawler.HostPacer.MAX_INTERVAL and pacer.interval_of("b") == 1.0


def test_get_tries_a_refused_request_again_after_retry_after(monkeypatch):
    answers = [_resp(SITE + "/x", 429, headers={"retry-after": "7"}), _resp(SITE + "/x", 503), _resp(SITE + "/x", 200)]
    calls, slept = [], []

    async def fake_get(client, url, domains):
        calls.append(url)
        return answers.pop(0)

    async def sleep(s):
        slept.append(s)

    monkeypatch.setattr(crawler, "get_limited_async", fake_get)
    pacer = crawler.HostPacer(0)
    resp = asyncio.run(crawler._get(httpx.AsyncClient(), SITE + "/x", pacer, sleep=sleep))
    assert resp.status_code == 200 and len(calls) == 3
    assert slept == [7.0, 60.0]                      # Retry-After, then 30 s × the second attempt
    assert pacer.interval_of("www.example.org") == 2.0   # slowed down by the 429


def test_get_gives_up_after_the_retries(monkeypatch):
    async def fake_get(client, url, domains):
        return _resp(url, 429)

    async def sleep(s):
        pass

    monkeypatch.setattr(crawler, "get_limited_async", fake_get)
    resp = asyncio.run(crawler._get(httpx.AsyncClient(), SITE + "/x", None, sleep=sleep))
    assert resp.status_code == 429


# --------------------------------------------------------------------------- what may be removed

def test_a_host_that_keeps_failing_is_not_asked_again(monkeypatch):
    calls = []

    async def fake_get(client, url, domains):
        calls.append(url)
        return _resp(url, 503)

    async def sleep(s):
        pass

    monkeypatch.setattr(crawler, "get_limited_async", fake_get)
    monkeypatch.setattr(crawler, "CRAWL_RETRIES", 0)
    pacer = crawler.HostPacer(0)

    async def run():
        for i in range(crawler.CRAWL_HOST_MAX_FAILURES):
            assert (await crawler._get(httpx.AsyncClient(), f"{SITE}/{i}", pacer, sleep=sleep)).status_code == 503
        with pytest.raises(crawler.HostDown):
            await crawler._get(httpx.AsyncClient(), f"{SITE}/next", pacer, sleep=sleep)
        # another host is still asked
        assert (await crawler._get(httpx.AsyncClient(), "https://other.example.org/", pacer, sleep=sleep)).status_code == 503
    asyncio.run(run())
    assert len(calls) == crawler.CRAWL_HOST_MAX_FAILURES + 1


def test_removal_plan():
    unreached = [f"{SITE}/p{i}" for i in range(10)]
    # nothing failed: what was not reached is gone, as before
    assert crawler.removal_plan(unreached, set(), 0, 1000) == (sorted(unreached), "")
    # a few failures, as in a normal week (6 network errors on 9/11/2026): still removed
    assert crawler.removal_plan(unreached, set(), 6, 1000, requests=5000)[0] == sorted(unreached)
    # many requests failed: only what the site says is gone
    removed, note = crawler.removal_plan(unreached, {f"{SITE}/p1"}, 260, 1000, requests=5800)
    assert removed == [f"{SITE}/p1"] and "260 requests failed" in note
    # too many at once: none
    many = [f"{SITE}/q{i}" for i in range(300)]
    removed, note = crawler.removal_plan(many, set(), 0, 1000)
    assert removed == [] and "none removed" in note


def test_cleanup_allowed():
    assert sync.cleanup_allowed(400, 70000)          # under the minimum always allowed
    assert sync.cleanup_allowed(3000, 70000)         # under 5%
    assert not sync.cleanup_allowed(7371, 65000)     # 30/11/2026
    assert not sync.cleanup_allowed(46841, 70000)    # 1/12/2026


# --------------------------------------------------------------------------- a whole crawl

@pytest.fixture
def site(tmp_path, monkeypatch):
    cache, docs = tmp_path / "cache", tmp_path / "docs"
    cache.mkdir()
    docs.mkdir()
    for mod in (crawler, crawl_state):
        monkeypatch.setattr(mod, "CRAWL_CACHE_DIR", cache)
        monkeypatch.setattr(mod, "DOCUMENTS_DIR", docs)
    monkeypatch.setattr(crawl_state, "STATE_FILE", cache / "crawl_state.json")
    monkeypatch.setattr(crawler, "CRAWL_ALLOWED_DOMAINS", ["www.example.org"])
    monkeypatch.setattr(crawler, "CRAWL_EXTRA_START_URLS", [])
    monkeypatch.setattr(crawler, "CRAWL_EXCLUDE_PATTERNS", [])
    monkeypatch.setattr(crawler, "CRAWL_DELAY_SECONDS", 0)
    monkeypatch.setattr(crawler, "CRAWL_RETRY_MAX_WAIT", 0)
    monkeypatch.setattr(crawler, "CRAWL_FAILURE_TOLERANCE", 0)   # one refused hub is enough in this small site
    class NoPacer:
        def interval_of(self, host):
            return 0

        async def wait(self, host):
            return None

        def slow_down(self, host):
            pass

        def failed(self, host):
            pass

        def answered(self, host):
            pass

        def down(self, host):
            return False

    monkeypatch.setattr(crawler, "HostPacer", NoPacer)
    monkeypatch.setattr(crawler, "save_link_texts", lambda texts: 0)
    monkeypatch.setattr(crawler, "save_page_attachments", lambda pages: 0)
    monkeypatch.setattr(crawler, "indexed_by_news_sync", lambda url: False)
    pages: dict[str, tuple[int, str]] = {}

    async def fake_get(client, url, domains):
        status, html = pages.get(url, (404, "<html>nope</html>"))
        return _resp(url, status, html)

    monkeypatch.setattr(crawler, "get_limited_async", fake_get)
    return pages, cache


def _urls(cache):
    index = json.loads((cache / "index.json").read_text(encoding="utf-8"))
    return {p["url"] for p in index["pages"]}


def test_pages_behind_a_refused_page_are_kept_and_really_gone_ones_removed(site):
    pages, cache = site
    home, hub, a, b, c = (SITE + "/", SITE + "/hub", SITE + "/a", SITE + "/b", SITE + "/c")
    pages.update({home: (200, _page("Home", ["/hub", "/a"])), hub: (200, _page("Hub", ["/b", "/c"])),
                  a: (200, _page("A")), b: (200, _page("B")), c: (200, _page("C"))})
    asyncio.run(crawler.crawl(start_url=home))
    assert _urls(cache) == {home, hub, a, b, c}

    # the hub answers 429 to every attempt: b and c are not reached, and nothing is removed
    pages[hub] = (429, "<html>Too Many Requests</html>")
    asyncio.run(crawler.crawl(start_url=home))
    assert _urls(cache) == {home, hub, a, b, c}
    asyncio.run(crawler.crawl(start_url=home, incremental=True))
    assert _urls(cache) == {home, hub, a, b, c}

    # the site answers again: c is gone (404), a is no longer linked; both removed
    pages[hub] = (200, _page("Hub", ["/b", "/c"]))
    pages[home] = (200, _page("Home", ["/hub"]))
    del pages[c]
    asyncio.run(crawler.crawl(start_url=home))
    assert _urls(cache) == {home, hub, b}


def test_a_skipped_cleanup_removes_nothing_and_sends_an_email(monkeypatch):
    sent = []
    monkeypatch.setattr(sync, "removable_chunks", lambda stale: (46841, 70000))
    monkeypatch.setattr(sync, "remove_sources", lambda stale: pytest.fail("must not remove"))
    monkeypatch.setattr(sync, "_notify", lambda subject, body: sent.append((subject, body)))
    assert sync.remove_stale({"https://www.example.org/a"}) == 0
    assert len(sent) == 1 and "46841" in sent[0][1]
    monkeypatch.setattr(sync, "removable_chunks", lambda stale: (12, 70000))
    monkeypatch.setattr(sync, "remove_sources", lambda stale: 12)
    assert sync.remove_stale({"https://www.example.org/a"}) == 12 and len(sent) == 1


# --------------------------------------------------------------------------- the crawler's own refusals

def test_our_refusals_are_not_failures_of_the_site(monkeypatch):
    """7/12/2026: five archives over 100 MB in a row, served normally, made the crawl stop asking the
    site of the attachments (1,134 of them not read again). A file over the limit or a redirect outside
    the allowed domains is the crawler's refusal: the site is still asked. A network error still counts."""
    from crawler.netpolicy import NotAllowed, TooLarge
    calls = []
    errors = [TooLarge("body over 100 MB", request=httpx.Request("GET", SITE)),
              NotAllowed("address not allowed: https://spid.example.net/", request=httpx.Request("GET", SITE))]

    async def fake_get(client, url, domains):
        calls.append(url)
        if "/big" in url:
            raise errors[len(calls) % 2]
        if "/down" in url:
            raise httpx.ConnectError("refused", request=httpx.Request("GET", url))
        return _resp(url, 200)

    monkeypatch.setattr(crawler, "get_limited_async", fake_get)
    pacer = crawler.HostPacer(0)

    async def run():
        for i in range(crawler.CRAWL_HOST_MAX_FAILURES * 2):
            with pytest.raises((TooLarge, NotAllowed)):
                await crawler._get(httpx.AsyncClient(), f"{SITE}/big{i}", pacer)
        assert not pacer.down("www.example.org")
        assert (await crawler._get(httpx.AsyncClient(), f"{SITE}/page", pacer)).status_code == 200
        for i in range(crawler.CRAWL_HOST_MAX_FAILURES):
            with pytest.raises(httpx.ConnectError):
                await crawler._get(httpx.AsyncClient(), f"{SITE}/down{i}", pacer)
        assert pacer.down("www.example.org")
    asyncio.run(run())
    assert len(calls) == crawler.CRAWL_HOST_MAX_FAILURES * 3 + 1


def test_a_file_over_the_limit_does_not_make_the_crawl_keep_unlinked_pages(site, monkeypatch):
    """A refusal of ours is not a failed request: the run stays healthy and a page no longer linked is removed."""
    from crawler.netpolicy import TooLarge
    pages, cache = site
    home, a, big = SITE + "/", SITE + "/a", SITE + "/archivio.rar"
    pages.update({home: (200, _page("Home", ["/a", "/archivio.rar"])), a: (200, _page("A"))})
    plain = crawler.get_limited_async

    async def fake_get(client, url, domains):
        if url == big:
            raise TooLarge(f"body over 100 MB: {url}", request=httpx.Request("GET", url))
        return await plain(client, url, domains)

    monkeypatch.setattr(crawler, "get_limited_async", fake_get)
    asyncio.run(crawler.crawl(start_url=home))
    assert _urls(cache) == {home, a}
    pages[home] = (200, _page("Home", ["/archivio.rar"]))
    asyncio.run(crawler.crawl(start_url=home))
    assert _urls(cache) == {home}


# --------------------------------------------------------------------------- excluded PDFs

def test_an_excluded_pdf_is_not_followed_as_a_link_nor_saved(site, monkeypatch):
    """7/12/2026: the office-hours prospectus, excluded with pdf_exclude_patterns, was indexed anyway:
    the patterns only kept it out of the page's attachments, and the link was followed like any other."""
    pages, cache = site
    monkeypatch.setattr(crawler, "CRAWL_PDF_EXCLUDE_PATTERNS", ["orario-uffici-"])
    home = SITE + "/"
    excluded = SITE + "/allegati/orario-uffici-testuale.pdf"
    served = SITE + "/documento/orario-uffici-scarica"          # a PDF behind an address without .pdf
    kept = SITE + "/allegati/regolamento.pdf"
    pages.update({home: (200, _page("Home", ["/allegati/orario-uffici-testuale.pdf", "/documento/orario-uffici-scarica",
                                             "/allegati/regolamento.pdf"]))})
    asked = []
    plain = crawler.get_limited_async

    async def fake_get(client, url, domains):
        asked.append(url)
        if url in (excluded, served, kept):
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4 test",
                                  request=httpx.Request("GET", url))
        return await plain(client, url, domains)

    monkeypatch.setattr(crawler, "get_limited_async", fake_get)
    assert crawler.should_skip(excluded) and not crawler.should_skip(kept)
    assert not crawler.should_skip(SITE + "/it/page/orario-uffici-pagina")   # the patterns are for PDFs only
    assert [u for u, _ in crawler.extract_pdf_links(pages[home][1], home)] == [kept]
    asyncio.run(crawler.crawl(start_url=home))
    index = json.loads((cache / "index.json").read_text(encoding="utf-8"))
    assert {p["url"] for p in index["pdfs"]} == {kept}
    assert excluded not in asked
