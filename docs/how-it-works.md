<sub>[Zautte](../README.md) › [Documentation](README.md) › How it works</sub>

# How it works

What happens to a question, and how the site's pages and PDFs become searchable chunks.

## RAG Pipeline

Each question flows through this pipeline (`api/main.py`, then `answer()` in `api/rag.py`):

```
User question
     │
     ▼
0. PII_BLOCK check        — a question with personal data (tax code, IBAN, card, email, phone, or a first-person
                            introduction) gets a fixed "rephrase" reply: no search, no LLM, text not logged (api/pii.py);
   limits                 — daily limit or too many answers at once: 429 before anything else (api/quota.py, api/llm_gate.py)
1. redact()               — masks any residual personal data in the question (api/pii.py)
     │                      and gives the question its id (rid)
     ▼
   smalltalk.classify()   — greetings, thanks, compliments, insults: fixed reply, stop here (api/smalltalk.py)
     │
     ▼
2. cache lookup           — /chat (non-streaming) without history only
     │
     ▼
3. detect_language()      — Italian vs English (function words)
     │
     ▼
4. contextualize_query()  — follow-ups only: the LLM rewrites the question as a standalone one
     │
     ▼
5. retrieve_context()
     ├─ linked documents     — «posso partecipare a questo bando? https://…»: the document of the index with that address, whole (whole_documents)
     ├─ known facts          — curated texts from config/known_facts.json and the dynamic facts the jobs write (score 1.0)
     ├─ acts by number       — «determina n. 1200 del 2025»: the act looked up in the index by number and year (find_acts)
     ├─ grants by name       — «contributi alla Croce Rossa»: the grant cards of that beneficiary, with a summary (find_grants)
     ├─ expand_query()       — appends synonyms from config/synonyms.json
     ├─ embed_query()        — vectorizes the expanded query (Ollama bge-m3)
     ├─ hybrid_search()      — 21 different texts (3 × top-k): RRF of cosine (0.6) and BM25 (0.4);
     │                         a document published at several addresses is listed under one of them
     ├─ dedup + MIN_SIMILARITY — drops identical texts and chunks with cosine < 0.50
     ├─ rerank()             — title boost, "servizio" category boost, PDF, news, retired-domain and older-yearly-version penalties, same-source penalty
     ├─ known facts first, then chunks, cut to RETRIEVAL_TOP_K (7)
     ├─ news follow-ups      — the later news item that ends what a chosen news item announced (a ban revoked), put right after it
     ├─ attachment passages  — up to ATTACHMENT_PASSAGES (2) from the PDFs linked by the chosen pages
     ├─ document passages    — up to DOCUMENT_PASSAGES (2): the passage closest to the question of a document whose heading was chosen
     ├─ latest version       — the latest yearly version of a chosen document, when the search brought only an older one
     └─ article passages     — «articolo 18»: the passage where that article starts, in the documents chosen
     │
     ▼
   dead links             — links in the text of the chunks that answer 404/410 are replaced by a note (LINK_CHECK); not tried for a fact whose job has just read them
     │
     ▼
6. build_context_block()  — one header per chunk: title, type, link (no link for MIGRATED_DOMAINS)
     │
     ▼
7. build_prompt()         — system prompt (IT/EN: context only, bullet lists instead of tables, ask for details when the question has no object) + last 6 messages + context + today's date + question + suggested office
     │
     ▼
8. gap log                — 0 chunks, or best cosine < RETRIEVAL_CONFIDENCE (0.52)
     │
     ▼
9. LLM                    — Ollama, Claude API, Claude on AWS Bedrock or an OpenAI-compatible API, streaming or complete
     │
     ▼
Answer + sources (deduplicated; no URL for MIGRATED_DOMAINS)
```

When streaming finds no chunk at all, the LLM is not called: the answer is a fixed "not found" message followed by the suggested office.

### Messages With No Question

"grazie", "bravo", "ciao", "a presto" or an insult ask nothing of the site. `api/smalltalk.py` recognizes them when the message is short (up to 8 words and 80 characters) and made only of greeting, thanks, compliment, goodbye or insult words plus a few fillers ("sei", "molto", "mille", "per", "la"…): they get a fixed reply in Italian or English, with no retrieval and no model call, and stay out of the gap log and of the most frequent questions. A single content word ("grazie, e per la TARI?", "non è chiaro", "sì grazie") sends the message down the normal path. An insult is answered with an apology and an invitation to rephrase or to report the answer with 👎.

### Follow-up Questions

With a conversation history, `contextualize_query()` asks the LLM (`CLAUDE_REWRITE_MODEL`, `BEDROCK_REWRITE_MODEL`, `OPENAI_REWRITE_MODEL` or `OLLAMA_MODEL`) to rewrite the question as a standalone one, so that "and what are the requirements?" is searched together with its topic. The rewritten question drives retrieval, the office suggestion and the gap log; the LLM still receives the original question and the history. If the rewrite fails, is too long, or `QUERY_REWRITE=false`, the previous user question is appended instead.

When the context contradicts something the assistant wrote in a previous answer of the conversation, the prompt asks to say so in one sentence at the start, naming the wrong detail and the right one, and not to treat a premise of the user that repeats it as the user's mistake (since 0.62.8); a question that only asks for confirmation («sei certo?») still gets the answer the context supports, not a retraction.

### Known Facts

The four files in `config/` that describe a specific organisation (`known_facts.json`, `synonyms.json`, `offices.json`, `crawl_extra.json`) are not part of the repository (they live in the folder of `INSTANCE_DIR`, see [Configuration](configuration.md)): copy each `*.example.json` to the same name without `.example` and fill it in. Without them Zautte still starts, with no known facts, synonyms, offices or crawl overrides.

`config/known_facts.json` holds curated texts for topics the site covers poorly (opening hours, procedures, links). An entry is added to the context, ahead of the retrieved chunks and with score 1.0, when the question contains one of its `keywords` and one of its `require_any` words (whole single words: multi-word keywords never match). The optional `ignore_phrases` are removed from the question before that check, for words that mean something else inside a phrase: with `"ignore_phrases": ["centro storico"]` a fact on certificates that requires `storico` («stato di famiglia storico») is no longer added to a question about a chimney in the old town. Retrieved chunks from the same source are dropped.

A fact is true when it is written and may stop being true: two optional dates say when to look at it again. `"expires": "2026-12-13"` is the last day the fact is used; from the day after it is left out (no restart: the date is read at every question) and the answer comes from the pages again. Use it for what ends with the date, such as a fair or a call for applications, and check first what the answer becomes without the fact. `"review_by": "2026-12-02"` leaves the fact in use and only asks somebody to check it by that day: for a fact that goes on being useful but may have changed («the balance is due on 2 December» inside a fact on how to pay a tax, «not published yet»). A date that is not written `YYYY-MM-DD` never switches a fact off: it is logged and reported. `scripts/known_facts_report.py` mails the dates that are near or past (see [Operations](operations.md)).

The page a fact names as its `source` is read again every day (`scripts/known_facts_watch.py`), and the same mail says when it is gone from the site or its text changed, with the lines added and taken out; the item stays in the mail until the fact is edited. A fact whose source changes every day (a home page, a list of news) opts out with `"watch": false`; a site whose pages carry a column of latest news next to the article says where the article is (`facts_watch.content` in `crawl_extra.json`, see [Operations](operations.md)). A fact that says something is not there yet can ask to be told when it is: `"watch": {"url": "https://www.example.org/events", "appears": "christmas (programme|village) 2026"}` reports the day the page has that text (`url` defaults to the source; `"disappears"` is the opposite, for a fact built on something the page says today). The job changes no fact: it tells who keeps them. The mail can carry, for a page that changed, the model's proposal of what to change in the fact (`KNOWN_FACTS_DRAFT_MAX`): a help to read the change, never applied.

### Query Expansion

`expand_query()` appends the synonyms of every `config/synonyms.json` key that starts a word of the question (a key can be a stem: `"nubend"` matches «nubendi»; it never matches inside a word, so `"cie"` does not match «autosufficienti»). An entry is the list of words to add, or an object `{"add": [...], "unless": [...]}` when the key has another meaning next to certain words: the words are not added if one of the `unless` words (stems too) starts a word of the question, e.g. `"aperto": {"add": ["orari", "apertura"], "unless": ["consigli", "sedut"]}` keeps the opening hours out of a question about a «Consiglio comunale aperto». A key with a capital letter is an acronym: it matches only written as in the key and as a whole word, so `"CI": ["carta d'identità", "CIE"]` expands «il rinnovo della CI» but not «ci sono» or «CIIP»; the words of an acronym count for the known facts too («CI» brings the fact on the identity card as «carta d'identità» does). Examples:

- `"carta identità"` → `"documento identità CIE carta d'identità elettronica"`
- `"tari"` → `"tassa rifiuti raccolta rifiuti smaltimento rifiuti tributo rifiuti"`
- `"sue"` → `"sportello edilizia permesso costruire concessione"`

### Re-ranking

`rerank()` reorders chunks without using an additional model:

- **+0.02 for each query term** present in the chunk's title
- **+0.01** if the category is `"servizio"` (service pages)
- **-0.04** (`PDF_PENALTY`) for chunks of PDF files, so that at similar relevance the site's pages, written for citizens, come before PDFs; a PDF that is clearly more relevant (a form, a regulation) still makes the 7. On a reference index, where PDFs are most of the chunks, this small penalty raised retrieval quality (right page among the 7 chunks, MRR@7) without losing any test question. Manually uploaded TXT and DOCX files (inbox) have `doc_type` `document` and are not penalized; uploaded PDFs are
- **-0.04** (`NEWS_PENALTY`) for news items and their attachments (`category` `notizia` or `allegato`): many, and lexically close to the service pages they announce. Tuned on 22/10/2026 over 100 questions with a known page: the right page entered the first three for 3 more questions (72 → 75) and the news/noise passages among the 7 fell from 1.8 to 1.4 per question, while 10 news questions kept the same news on top (0.06 cost two of them the first place).
- **-0.03** (`MIGRATED_PENALTY`) for passages from retired domains (`MIGRATED_DOMAINS`), whose link cannot be opened: a page the user can open comes first at similar relevance.
- **-0.02 × years of distance, up to three** (`OLD_VERSION_PENALTY`) for an older yearly version of a transparency document («Compensi degli amministratori anno 2022» when «anno 2025» exists; `version_info()` groups the documents of a section whose titles differ only by numbers and punctuation, and also two documents whose titles were reworded from one year to the next, when both name the year as an edition («anno 2026», «2024/2026»), carry no date and no act number, are not acts, are of different years and share at least `NEAR_TITLE_SIMILARITY` (0.6) of their words: «Avviso … riservata ai dipendenti di ruolo … anno 2025» and «Avviso … riservata ai dipendenti a tempo indeterminato … anno 2026»), unless the question names that year. The same holds for the yearly pages of the sites («2026, censimento permanente della popolazione (annuale)» when «2023, …» exists), grouped by folder and title; news items and acts never form a series (an old news item is the record of that year), nor do pages of the same year («Comitato dei sindaci n. 1 del …», «n. 2 del …»).
- **-0.05 × n** if the same source has already appeared (penalizes duplicates)

Each chunk keeps its cosine score, which the confidence check and the sources list use.

### Passages of the attachments of the chosen pages

A page often says what a service is and leaves the figures to a PDF it links: the regulation with the distances, the table of fees. The search over the whole index does not always reach that PDF passage: a table reads badly as text, a sentence can be cut between two passages, and the PDF penalty works against it. So, once the chunks are chosen, `retrieve_context()` looks at the pages among them (not PDFs, known facts included) and at the PDFs each page links (`data/crawl_cache/page_attachments.json`, written by the crawler; pages linking more than 20 PDFs, such as a list of forms, are left out). For each attached PDF not already in the context it takes the passage closest to the question (cosine with the query vector), joined to the passage that follows it, and adds the best `ATTACHMENT_PASSAGES` (default 2; 0 turns this off) whose similarity is at least `MIN_SIMILARITY`, after the other chunks.

### News follow-ups

A ban, a closure or a temporary ordinance is announced in one news item and ended in another, days later, with a title that does not look like the question («the sea is bathable again»): the search finds the ban and not its revocation, and the answer gives a ban of months before as possibly still in force. For each news item among the chosen passages `news_followups()` (`indexer/vector_store.py`) looks, in the news of the following 90 days, for an item whose beginning says that something ended (revoked, reopened, again, restored, cancelled) and shares at least three words of five letters or more with the title of the first; the nearest in time is put right after it (at most two in all). Old news items are not penalised: they stay what they are, the record of what happened, with what happened next beside them.

### Dynamic known facts

Some answers need today's date or a figure that one document of the transparency portal holds (or, for the votes of the council's latest session, lines that are in the index but that no search brings up: `scripts/council_votes.py`): the sessions of the council, the events of the coming days, the calls for jobs open today, the latest acts, the pay of the administrators, the anti-corruption officer, the payment-timeliness indicator, the staff in service. The jobs in [Operations](operations.md) read them from the portals and write them as known facts in `KNOWN_FACTS_DYNAMIC_FILE` (same format as `known_facts.json`, one entry per subject); the API rereads the file when it changes, without a restart. Static facts come first, dynamic ones after.

### Documents linked in the question

«Posso partecipare a questo bando? https://…&dettaglio=176194» is a question about one document, named by its address. The search cannot find it: an address is not a sentence, its pieces («page», «id», the name of the portal) only bring unrelated passages of the same site, and the answer was «the link does not correspond to any document» although the call had been indexed the night before. `_linked_sources()` takes the links of the question that are addresses of documents of the index (`vector_store.sources_of_links()`: the same page with or without `www.`, over http or https, with or without the final slash, a fragment the index does not know dropped) and removes them from the text used for the search and for the known facts. Nothing is fetched: a link to a page that is not in the index stays in the question as it was. `vector_store.whole_documents()` then returns each document (at most `LINKED_DOCUMENTS`, 2) as one passage with score 1.0, put before the known facts and marked with a line that says it is the page linked in the question: its whole text, the passages joined in their order, when it is within `LINKED_DOCUMENT_CHARS` (40,000 characters, shared among the documents); of a longer one, the first passage and as many of the others as fit, the closest to the question first, in the order of the document, with «[…]» where something is left out and a note that says so. The whole text and not the closest passages, because the passage closest to «posso partecipare?» is not the one with the requirements: of the 17 passages of that call, the two with the requirements came after the eighth place. The document is listed under the answer even when the answer does not write its link.

### Acts asked for by number

«Cosa dice la determina n. 1200 del 2025?» cannot be searched: the BM25 side keeps only letters, and a card found by its number alone would not pass `MIN_SIMILARITY`. `parse_act_query()` reads the kind («determina», «delibera», «ordinanza», «decreto» or none), the number and the year; `vector_store.find_acts()` returns the first passage of the acts with that number and year, from the transparency cards and documents («Numero: 1200/2025; Data: …»), from the acts a transparency page lists in blocks («Ordinanze 34/2026 31/07/2026») and from the entries of the acts job («Delibera di Giunta comunale n. 293 del 31/12/2025»), filtered by kind (read from the document type, then the section, then the title). «Di giunta» or «di consiglio» keeps the resolutions of that body with the transparency cards of the same date. The index of numbers is built at the first lookup and dropped on reload. When the question asks for the act's text («dammi il testo completo della delibera n. 121 del 2026», «di cosa parla», «cosa dice», «riassunto»: `_ACT_TEXT_RE`), `_with_act_texts()` puts in place of the first passage the act from its beginning, in its order, through `vector_store.whole_documents()` without the query vector: the transparency cards only when there are any (the entry of the acts job is one passage and stays as it is), within `LINKED_DOCUMENT_CHARS`, with a note that says when it is cut and that the whole text is on the page of the act; of a cut act, `document_passages()` adds the passage closest to the question when the beginning does not have it («cosa dice la delibera n. 121 sulla FISI?»). The act's text goes first, before the known facts; of an act named by number, the passages the search found in it (at most `ACT_SEARCH_PASSAGES`, 2) are added after the `RETRIEVAL_TOP_K` places, because the known facts the words of the question bring («delibera di Consiglio», «testo») can take all of them. The first passage alone names the act and lists its attachments: with it, asked for the text of a resolution approving minutes of 357 passages, the model answered that it had only the certificate of publication (29/11/2026).

A name the question writes with capitals, two to four words («Giorgio Vanni», «Max Gazzè»), is looked up word for word: `vector_store.name_passages()` takes the rarest of its words from the BM25 index, keeps the passages where the whole name appears, one per document, and gives nothing when more than `NAME_MAX_DOCUMENTS` (30) documents contain it («San Benedetto», «Consiglio Comunale»). At most `NAME_PASSAGES` (3) of them, the ones with the name most often first, then the most recent, are added after the `RETRIEVAL_TOP_K` places whatever their semantic score: a name is a small part of a long passage, and the three passages of the Christmas programme that named the singer scored 0.19-0.37 against «Hai qualche informazione su Giorgio Vanni?», under `MIN_SIMILARITY`; nothing in the whole index reached 0.50, and the answer was the fixed «no information» one (30/11/2026).

### Grants to a named beneficiary

«Quali contributi ha ricevuto la Croce Rossa nel 2025?» found an act that mentions the Red Cross, not its grant card: among twenty thousand cards a name is drowned by the acts that cite it. `vector_store.find_grants()` indexes the cards of the grants section («Beneficiario: …; Importo: …; Data atto: …») by the distinctive words of the beneficiary's name (generic words such as «associazione», «srl», «onlus» and the name of the town are dropped; anonymised beneficiaries have none). When the question is about money given to someone it names, a beneficiary matches when all its words, or two of them, or one that few beneficiaries have, are in the question; more than ten matching names means the words are too generic and the search is left alone. A summary (names, number of cards, years, sum of the amounts) and the most recent cards (of the year asked, when given) are put before the search results.

### The passage with the figure, the latest version, the article

- **Document passages** (`document_passages()`, `DOCUMENT_PASSAGES`): when the search picked the first passage of a document in several passages (the heading that names it and lists its attachments), the passage of the same document closest to the question is added: the indicator or the table is in the attachment, not in the heading.
- **Latest yearly version** (`latest_version_passages()`): when the chosen passage is an older yearly version and the latest version did not come up at all (a plan of 1,100 passages), the passage of the latest version closest to the question is added, unless the question names a year. The prompt asks to answer with the latest of the versions the context holds and to say which year each detail comes from (since 0.62.8: the signatory of a notice of 2025 had been given to the one of 2026).
- **The act of each passage** (`_with_act_labels()`, `vector_store.act_labels()`): an act read in full gives its number and date in its first passage only, and the others carry its subject. Two orders with the same subject, one for July and one for August, were told as a single act. The label of each source of the transparency section now says the act («atto=Ordinanza n. 34 del 31/07/2026»), read from the first passage of the same document as the register gives it; the prompt tells the model that two sources with the same title and a different act are different acts. The transparency job also writes that line in every passage after the first of the acts it indexes (`_with_act_line()`), and stores the label in the metadata. An answer that names an act by that number and date lists the act among its sources (`shown_sources()`, since 0.62.4). The prompt also asks to give the abbreviations of the bodies that approved an act as they are written («delibera C.S. 157», «D.G.C. n. 168») and to explain them only with a meaning the context gives (since 0.62.5): «C.S.» had been written out as «Consiglio Comunale».
- **Article passages** (`article_passages()`): «cosa dice l'articolo 18 del regolamento?» finds the regulation but another passage of it; when the question names an article, the passage where that article starts (a heading such as «Art. 18 - Composizione», not a mention in a sentence), joined to the one that follows, is taken from the documents chosen and from the PDFs their pages link, and put first.

### Office Suggestion

`suggest_office()` matches the question against the keywords in `config/offices.json` (whole words, case-insensitive, first match wins; the `ignore_phrases` of an office are removed from the question first, so that a keyword inside a name, such as a tree in the name of a square, does not call that office) and returns the office with a link (`SITE_URL` + `path`, or `url`). When an office matches, the suggestion goes into the prompt: with context, as an instruction to point to that office if the context does not really answer; without context, after the "nothing found" note.

### Response Cache

Complete answers from `/chat` (non-streaming) to questions without history are cached in memory, per API process, in an LRU of 200 entries; an entry is reused for 6 hours at most and not on another day, because the prompt carries today's date (the cache is also emptied on every restart and on every index reload, e.g. after a sync). The key is the SHA-256 of the masked question, lowercased and stripped. `/chat/stream`, used by the widget, is never cached.

### Gap Log

Questions with 0 chunks, and *weak* retrievals where even the best chunk is below `RETRIEVAL_CONFIDENCE` (0.52), are appended to `data/gaps.jsonl` as `{ts, query, chunks, weak, rid}`. `query` is the rewritten question after personal-data masking, truncated to 200 characters, with no user. Admin endpoint: `GET /gaps`. Entries expire after `RETENTION_GAPS_DAYS`.

---

## Crawler

`crawler/crawler.py` — async crawler based on httpx and BeautifulSoup. Requests are sequential, with a `CRAWL_DELAY_SECONDS` pause after each processed response and, whatever the outcome, at least `CRAWL_HOST_INTERVAL` seconds between two requests to the same host (a 429 doubles that host's interval, up to 10 s; the pause after each response used to be skipped after an error, and after the first 429 of the Comune's site the requests left every 125 ms). An answer 429, 500, 502, 503 or 504 is tried again up to `CRAWL_RETRIES` times, after the `Retry-After` the site gives or 30 s per attempt (at most `CRAWL_RETRY_MAX_WAIT`); a 30-second timeout and redirects followed; cookies are cleared before every request (a WordPress view-counter cookie grew until Apache answered 400 to every request).

### How It Works

1. **BFS** (breadth-first) starting from `SITE_URL` and the `extra_start_urls` in `config/crawl_extra.json`
2. Rewrites links to alias hosts onto their canonical host (`url_aliases` in `crawl_extra.json`: for example when the CMS serves the same attachment under a path prefix on several hosts) and the forms of one page onto one address (`page_aliases`: with and without `www.`, under `/index.php/`, with parameters that do not change the page), then follows only links to domains in `CRAWL_ALLOWED_DOMAINS` (the domain itself and its subdomains; never IP addresses or hosts resolving to private addresses, see `CRAWL_BLOCK_PRIVATE_IPS`; every redirect is checked, and downloads are capped by `CRAWL_MAX_PAGE_MB` and `CRAWL_MAX_FILE_MB`)
3. Skips URLs containing any of the `CRAWL_EXCLUDE_PATTERNS` (plus `exclude_patterns` from `crawl_extra.json`), deeper than `CRAWL_MAX_PATH_DEPTH` (10 segments; per-domain limits in `domain_max_path_depth`), or repeating a non-numeric path segment (CMS breadcrumb loops); links to PDFs (and PDFs found among a page's attachments) are also skipped when they contain one of the `pdf_exclude_patterns`
4. For each HTML page (responses with HTTP status ≥ 400 are skipped):
   - Extracts text with `clean_text()` (removes nav, footer, widgets, noise lines)
   - Extracts the title with `extract_title()`
   - Extracts metadata with `extract_metadata()` (category, section, date, service status)
   - Saves a `.json` in `data/crawl_cache/pages/` (pages with less than 100 characters of text are skipped)
5. Downloads PDFs (links ending in `.pdf` on allowed domains) into `data/documents/`, keeping only HTTP 200 responses that start with `%PDF`; known PDFs whose file is missing or invalid are dropped from the base index so that they are fetched again (in incremental mode a PDF whose hash is unchanged is skipped and stays out of `index.json` until the next full sync)
6. Removes from state and index the known URLs that answered 404 or 410 and, only when (almost) no request of the run failed (429, 5xx or a network error after the retries: at most `CRAWL_FAILURE_TOLERANCE`, or 0.5% of the requests), the known URLs not reached in this run (known PDFs still linked from a page count as reached, even though they are not downloaded again): a page that answers 429 hides every link under it, and on 30/11/2026 and 1/12/2026 the pages behind it were removed as if deleted from the site. Never more than `CRAWL_REMOVE_MAX_SHARE` of the known URLs at once (at least 50). A full crawl, which starts from nothing, takes back from the previous index the known pages it neither read nor removed. The syncs then remove from the store at most `STALE_REMOVAL_MAX_SHARE` of the passages of the crawled sites (`STALE_REMOVAL_MIN_CHUNKS` always allowed); past that they skip the cleanup, log an error and send an email to `FEEDBACK_NOTIFY_EMAIL`. A host that fails `CRAWL_HOST_MAX_FAILURES` times in a row is not asked again in that crawl; a file over the size limit or a redirect outside the allowed domains is the crawler's own refusal, not a failure of the site, and counts for neither rule
7. Updates state in `data/crawl_cache/crawl_state.json`
8. Saves the index in `data/crawl_cache/index.json`
9. Saves in `data/crawl_cache/pdf_link_texts.json` the text of the links to each PDF seen in this run (the most descriptive one, without "Download", "PDF" or file sizes); PDFs not linked in this run keep their previous text. Links on unchanged pages count too
10. Saves in `data/crawl_cache/page_attachments.json`, for each page read in this run, the PDFs it links (the search uses them, see "Passages of the attachments of the chosen pages"); pages not read keep their list. `venv/bin/python -m scripts.page_attachments` fills the file for the pages already crawled, without a crawl

### Incremental Mode

```sh
python -m crawler.crawler --incremental
```

In incremental mode the crawler:
- Loads the existing index as a base
- Still downloads every page (to discover its links), but compares the MD5 hash of the decoded HTML text (raw bytes for PDFs) with the stored one and skips text extraction and saving when it is unchanged
- Marks the changed URLs, so that `scripts.sync incremental` re-indexes only those

State is managed by the `CrawlState` class in `crawler/state.py`.

### Metadata Extraction

`extract_metadata(html, url)` returns:

| Field            | How it is determined                                     |
|------------------|----------------------------------------------------------|
| `category`       | URL path: `/services/`, `/service/` → `servizio`; `/news/`, `/news-category/`, `/notizie/` → `notizia`; `/faq` → `faq`; `/documents/`, `/public_documents/` → `documento`; `/topics/` → `argomento`; otherwise `pagina` |
| `section`        | Host name, by the rules in `section_rules` of `crawl_extra.json` (`{"host_contains": "suap", "section": "suap"}`, first match wins); `sito_principale` when none matches |
| `date`           | First of the meta tags `article:modified_time`, `article:published_time`, `date`, `DC.date`, `last-modified`, else the first `<time datetime>`; truncated to `YYYY-MM-DD` |
| `service_status` | `servizio` pages only: "servizio attivo" → `attivo`; "servizio non attivo"/"servizio sospeso" → `non attivo` |

### Text Cleaning

`clean_text()` takes the text from `<main>` (or the first element whose id contains content/main/body, then whose class contains content/main/article, then `<article>`, then `<body>`) and removes:
- Tags `<script>`, `<style>`, `<noscript>`, `<nav>`, `<header>`, `<footer>`, `<aside>`, `<form>`, `<iframe>`
- Elements hidden from view (`hidden` attribute, `display:none`, zero font size or opacity, far off-screen), so text meant only for a machine reader cannot reach the index (a defence against prompt injection)
- CSS elements with classes `feedback`, `rating`, `survey`, `cookie`, `breadcrumb`, `pagination`, etc.
- Noise lines: "go to page", "read more", "share", "print", page numbers, etc.
- Lines shorter than 4 characters

The result has one line per text block, without blank lines.

---

## Indexer

### Semantic Chunking (`indexer/chunker.py`)

The chunking strategy works in two levels:

1. **Split by paragraph** (blank lines). Crawled pages and PDFs come out of extraction with single newlines only, so in practice this applies to inbox TXT/DOCX files: a web page or a PDF is a single block
2. **If the block exceeds 1200 characters** (`MAX_PARAGRAPH_CHARS`): further split with `RecursiveCharacterTextSplitter` (150-character overlap; separators `. `, `, `, space)

For each chunk:
- The **page title** is prepended (improves semantic retrieval)
- Noise lines are removed (navigation, "access the service", "with SPID", etc.)
- Chunks shorter than **80 characters** are discarded

Each chunk's metadata includes `source` (URL), `title`, `doc_type` (`html`, `pdf`, or `document` for inbox TXT/DOCX), `chunk_index`, `chunk_total`; HTML chunks add `category`, `section`, `date`, `service_status`; crawled PDF chunks add `pdf_pages`; inbox chunks add `category`, `filename` and `origin: "inbox"`; news chunks carry `origin: "news"` and the chunks of the registers of acts (`scripts.sync acts`) `origin: "acts"`, `category: "atto"` and the date of the act.

The `title` of a crawled PDF is its internal `/Title`, or the cached file name (URL path plus a hash, such as `Engine_RAServeFile.php_f__Allegato_B_2022.pdf_bca21d565d62`) when there is none. Many `/Title` values say nothing (the organization's name, "Layout 1", "Microsoft Word - …"), so search results also carry a `display_title`, chosen at query time by `indexer/titles.py`: the `/Title` when it is informative and not shared by 5 or more PDFs, otherwise the file name taken from the URL and cleaned up ("Rendiconto consolidato 2020"), cut at 90 characters. When the file name is generic too ("Allegato B 2022", "DD 665-25"), the title comes from the start of the document (the first chunk): the "Oggetto:" line of resolutions and decrees, or the first line after the letterhead, followed by the file name in brackets ("Piano Dettagliato degli Obiettivi P.D.O. 2022 (Allegato B 2022)"). The text of the link that points to the PDF on the site (`data/crawl_cache/pdf_link_texts.json`, written by the crawler) comes first when it has at least three words or is not shorter than the other candidates: it is the label the site's editors chose ("Delibera di Giunta n. 75 del 12/05/2016 …"). PDFs linked only from pages that are no longer crawled, such as those on `MIGRATED_DOMAINS`, have no link text. The sources and the LLM context use `display_title`; the stored title and the ranking do not change.

### Embedding (`indexer/embedder.py`)

Embeddings are generated via Ollama using the `bge-m3` model (1024 dimensions, multilingual, 8192-token context). `bge-m3` replaced `mxbai-embed-large` as the default after a retrieval comparison on a reference index, where it put the right page among the 7 chunks passed to the LLM far more often. To switch model see [Changing embedding model](operations.md#changing-embedding-model).

- Uses Ollama's `/api/embed` endpoint with **native batches** (16 texts per call)
- If a batch is rejected, its texts are sent one at a time; after 3 consecutive rejected batches, the rest of the run goes one text at a time
- 5xx and network errors: 3 retries with exponential backoff (1, 2, 4 s plus jitter)
- A text rejected for exceeding the model's context is cut client-side to 800, then 500, then 300 characters; other rejections fall back to the legacy `/api/embeddings` endpoint
- Control characters are replaced with spaces and texts are capped at 6000 characters; if everything fails the chunk gets a zero vector flagged `needs_reembedding` (`python -m scripts.sync reembed` computes it again)
- `embed_query()` for user queries (single call)

### Main Indexer (`indexer/indexer.py`)

```sh
python -m indexer.indexer              # index sources not yet in the vector store
python -m indexer.indexer --reset      # clear and re-index
python -m indexer.indexer --stats      # show statistics
python -m indexer.indexer --only-html  # HTML pages only
python -m indexer.indexer --only-pdf   # PDFs only
```

Reads `data/crawl_cache/index.json`. For each document it compares the new chunks with the stored ones: only new or changed chunks (or chunks with a zero vector) are embedded, in groups of 50; the others only have their metadata refreshed, and chunks of the same source that no longer exist are removed. Disk writes are deferred: a checkpoint every 30 minutes and one at the end.

### PDF readers (`indexer/pdf_extractor.py`)

A PDF is read with pypdf, page by page, within `PDF_MAX_PAGES`, `PDF_MAX_CHARS` and `PDF_MAX_SECONDS`. When pypdf gives up (a content stream with too many tokens, a stream above its decompression limit, a malformed object) or finds no text, pdfminer.six reads the file. When the text is still not legible (`legible()`: a scan, a file whose fonts have no Unicode map), and `pdftoppm` and `tesseract` are installed (`PDF_OCR`), the first `PDF_OCR_MAX_PAGES` pages are rendered at `PDF_OCR_DPI` and recognised in `PDF_OCR_LANG`, within `PDF_OCR_MAX_SECONDS`; the OCR text replaces the illegible one only when it is legible itself. A text is legible when letters are at least twenty and a third of its characters, with no more than a fifth of odd characters, once the dots and lines a form leaves to write on are left out; a table of figures, which has fewer letters, is legible when there are at least ten words (five different) and half of what stands between two spaces is a word or a number as people write them. An attachment published as a picture (.jpg, .png, .tif…) goes through tesseract the same way (`ocr_image`). The same readers serve the crawler, the document inbox and the attachments of the transparency portal.

### Document Inbox (`scripts/inbox_indexer.py`)

Allows indexing manually uploaded documents:

```sh
# Place files in:
data/inbox/resolution.pdf
data/inbox/resolution.json   # optional metadata

# Process manually:
python -m scripts.inbox_indexer

# Or in watch mode (polling every 60s; --interval to change it):
python -m scripts.inbox_indexer --watch
```

**Supported formats**: PDF, TXT, DOCX

**Optional metadata** (`.json` file alongside the document; defaults: file name without extension as title, `file://<name>` as source, category `documento`):
```json
{
    "title": "Resolution no. 15 of 2024",
    "source_url": "https://www.myorg.com/documents/2024/15",
    "category": "resolutions"
}
```

Processed files are moved to `data/inbox/processed/` (or `data/inbox/errors/` on failure, or with less than 100 characters of text). Inbox chunks are marked `origin: "inbox"`, so the stale-source cleanup of the syncs never removes them. The `full`, `incremental`, `full-index` and `inbox` modes of `scripts.sync` also process the inbox (`news`, `acts` and `reembed` do not).

---

## Vector Store

`indexer/vector_store.py` — numpy implementation, no external database.

### Data Structure

Three files on disk, written atomically (temporary file + rename):

| File                          | Content                          |
|-------------------------------|----------------------------------|
| `data/vectorstore/embeddings.npy` | numpy matrix (N × 1024) float32 |
| `data/vectorstore/metadata.json`  | List of dicts with chunk text and metadata |
| `data/vectorstore/ids.json`       | List of IDs (MD5 hashes)         |

### Cosine Search

Vectors are normalized at insertion. Search is a simple matrix product:

```python
scores = _embeddings @ query_vector   # cosine similarity
```

### Hybrid Search (BM25 + Vector)

`hybrid_search()` combines the two rankings via **Reciprocal Rank Fusion (RRF)**:

```
final_score(doc) = 0.6 × RRF_vector(doc) + 0.4 × RRF_bm25(doc)
RRF(rank) = 1 / (60 + rank + 1)
```

Each ranking considers top_k × 20 candidates. Results are ordered by fused score, but each hit's `score` is its cosine similarity, which `MIN_SIMILARITY` and `RETRIEVAL_CONFIDENCE` use. A text already taken is skipped while the top_k results are collected: a page indexed under several addresses (www and bare host, `/index.php/`, `?type=3`) gives one result, not one per address, so its copies do not push the other pages out.

The BM25 index (`BM25Okapi`, lowercase letter-only tokens: numbers are not indexed) is built when the store is loaded and rebuilt before the next search whenever chunks were added or removed. It requires the `rank-bm25` package; without it the search uses the vector ranking only.

### Idempotent Upsert

`upsert_chunks()` identifies each chunk with an MD5 hash of `source_url + chunk_index + text[:64]`. If the ID exists, vector and metadata are replaced in place; otherwise the chunk is appended. A chunk passed without a vector (unchanged text) only has its metadata refreshed; a zero vector is stored but flagged `needs_reembedding`. This makes the operation safe to run multiple times.

### Operational Note

The vector store is loaded into memory once by the API process (at startup, or at the first query if Ollama was unreachable); `start.sh` runs a single process for IPv4 and IPv6 (`api/serve.py`). Chunks added by a standalone `indexer.indexer` or `inbox_indexer` run are not visible until the API reloads or restarts. After `scripts.sync`, the `news` mode asks the API to reload the index without restarting; the other modes request a restart (done directly when run as root, otherwise left as a request file for the root watchdog).

---

← [Configuration](configuration.md) · [Documentation index](README.md) · [Backend API](api.md) →
