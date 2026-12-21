<sub>[Zautte](../README.md) › [Documentation](README.md) › Operations</sub>

# Operations

Running Zautte in production: scheduled jobs, the FreeBSD service, monitoring and troubleshooting.

## Periodic Operations

### Orchestrator `scripts/sync.py`

Single command to coordinate crawl + indexing:

```sh
# Full crawl + re-index of everything: the index is not cleared and stays usable;
# sources no longer on the site are removed (except MIGRATED_DOMAINS)
python -m scripts.sync full

# Incremental update: re-indexes changed pages only, removes stale HTML sources
python -m scripts.sync incremental

# Process inbox folder only
python -m scripts.sync inbox

# Clear the store and re-index from data/crawl_cache/ without crawling
# (see "Changing chunking configuration")
python -m scripts.sync full-index

# Re-embed only the chunks with a zero vector (failed embeddings)
python -m scripts.sync reembed

# News published since the last run (see "News in near real time" below);
# --backfill indexes the whole archive of the news sources (one-off)
python -m scripts.sync news [--backfill]

# Registers of acts of a Nuvola portal, one passage per act (see "Registers of acts" below)
python -m scripts.sync acts
```

Every mode except `news` and `acts` ends by killing the `uvicorn api.main:app` processes so that the API reloads the vector store; the watchdog starts the service again within a minute. `news` and `acts` instead ask the running API to reload the store from disk (`POST /admin/reload`, no restart, no 502). The sync log is `/var/log/chatbot-sync.log`. Run as the unprivileged `zsync` account (see [Running the sync jobs without root](#running-the-sync-jobs-without-root)), the syncs leave the reload or restart to the watchdog.

### News in near real time (`scripts/news_sync.py`)

The weekly crawl leaves a news item out of the index for up to seven days. `scripts.sync news` runs every 15 minutes from cron and reads the sources configured in `config/crawl_extra.json` under `news` (the file is specific to each installation; `config/crawl_extra.example.json` shows the format). Three kinds are supported:

- a WordPress news site, such as a municipal bulletin (`wordpress_api`): WordPress REST API `wp/v2/posts`, full article text, date and categories; the state keeps the latest `modified` seen, so a run without news costs two HTTP requests and does not load the vector store;
- a news feed of the institutional site (`rss`): title, link and date;
- the public web preview of a Telegram channel (`telegram`, `https://t.me/s/<channel>`: no bot, no account, no API key). Some notices are posted only there (the extension of a weather alert, a closure). The preview shows the last twenty or so messages; a message that links to a page of the site or of the news sources is the announcement of a news item indexed from there and is skipped, the others are indexed as one passage each («Messaggio del <date> sul canale Telegram «<channel>». <text>», source = the permalink `https://t.me/<channel>/<n>`), replaced when edited. Messages without text (a photo without caption) or under 40 characters are left out. When the preview cannot be read, the run logs a warning, and an error once it has been unreadable for a day (`telegram_ok` in the state keeps the last good read).

For every new or modified item it indexes the article (text prefixed with "Notizia del <date> (<categories>)"), the site pages linked in the article (the twin news page, a service page: same text and metadata the crawler would produce, so the weekly crawl finds the chunks already there) and the PDF, ODT and DOCX attachments linked by the article or by those pages (downloaded to `data/documents/` like the crawler's PDFs; link texts feed the readable PDF titles). All these chunks carry `origin: news`: the incremental and full syncs never remove them as stale (news pages are not always reached by the crawl), but the crawler or a later news run can still replace them when the source changes. The state lives in `data/crawl_cache/news_state.json`; `--backfill` ignores it and indexes the whole archive (a few thousand articles: 1-2 hours), then, when run as root, emails a summary to `FEEDBACK_NOTIFY_EMAIL`.

`scripts/news_sync.sh` is the cron wrapper: same lock as the weekly syncs, so while one of them is running the news run just skips.

### Registers of acts (`scripts/acts_sync.py`)

Many municipalities publish their resolutions on a Nuvola portal (PalItalsoft): each register is a search form, the link to an act carries a token that expires, and the search by subject only finds the exact word of the title («eventi» does not find «Iniziative culturali autunno 2026»). The crawler cannot follow such pages. `scripts.sync acts` reads, for each register configured in `crawl_extra.json` under `acts` and for the last `years` years (default 2), the full index of the year (two requests: the form, for its token, then the results without filters) and indexes every act as a passage of its own: kind, number, date, subject, publication date and how to open it (the search page of the register, number and year). The address of a passage is the search page with a fragment (`?page_id=35564#atto-2026-151`), so every act is a separate source. The passages carry `origin: acts` and `category: atto`, with the date of the act: the weekly and monthly syncs do not remove them; the job replaces an act whose subject changes and removes one that is no longer in the index of a year read correctly (a year that cannot be read, or comes back empty when acts were known, keeps its acts). A run with nothing new does not load the vector store; otherwise it asks the API to reload it, like `news`.

It also writes the dynamic known fact `acts-latest` in `KNOWN_FACTS_DYNAMIC_FILE`: the last `latest` acts (default 10) of each register, injected when a question about acts asks for the latest ones («quali sono le ultime delibere di Giunta?»). The state lives in `data/crawl_cache/acts_state.json`. `venv/bin/python -m scripts.acts_sync --dry-run` reads the registers and prints a few passages and the fact without writing. `scripts/acts_sync.sh` is the cron wrapper (same lock as the other syncs; a run takes about a minute, then the embeddings of the new acts).

### Amministrazione trasparente on a Nuvola portal (`scripts/amt_sync.py`)

The same portals publish the «Amministrazione trasparente» as a tree of server-rendered pages (`?page_id=<P>&voceamt=<N>`): a page lists its sub-sections as tiles and its documents as blocks with a title, a description and the attachments. The link of an attachment carries a token that changes at every visit (it cannot be stored or shown), but its MD5 fingerprint is printed next to it. `scripts.sync amt` walks each section configured in `crawl_extra.json` under `amt.sections`, and for every document that is new or whose title, description or attachments changed it downloads the attachments, reads the text of the PDFs and indexes the document as one source: the address of its page with a fragment (`?page_id=36046&voceamt=450#bilancio-di-previsione-2026-2028`). The text of a passage says where the document is (the path of sections), what it is, the names of its attachments and the publication date, then the beginning of each attachment: the text kept per document (`max_chars`, default 60,000) is shared among its attachments (`max_attachments`, default 25), at least 4,000 characters each, so a long table of figures does not crowd out the report next to it. Unchanged documents are not downloaded again; a document no longer on a section read without errors is removed. Pages whose documents are listed through a search table (`page_id=753`, loaded by JavaScript) are not read yet and are counted in the log.

The passages carry `origin: amt` and `category: documento`: the weekly and monthly syncs do not remove them. The embeddings of the new documents weigh on the model that also answers the users, so the job runs at night and stops after `max_documents` new or changed documents (default 200) or `max_minutes` (default 150): what is left is picked up the next night. It indexes ten documents at a time and saves its state (`data/crawl_cache/amt_state.json`) after each group, so an interrupted run loses nothing.

A section can name the older copy of its documents (`"replaces"`: regular expressions matched, case-insensitively, against the decoded address of each indexed source, for example the files of a retired transparency portal kept under `MIGRATED_DOMAINS`). Once the section has been read in full and nothing is left for later, those sources are removed, once, and the answers cite the live pages instead of titles without a link. Check the list first: `venv/bin/python -m scripts.amt_sync --show-replaced [--section N]` prints the matching sources and their passages without removing anything. The text kept per document (`max_chars`, default 60,000 characters shared among its attachments) and the attachments read (`max_attachments`, default 25) can be set for a single section, for example to read budgets in full before their older copy is removed: when a section's own limits change, its documents are read again at the next run. Signed PDFs (`.pdf.p7m`) are opened and read like the others; spreadsheets (`.xlsx`, `.ods`, `.csv`), word processor files (`.docx`, `.odt`) and `.zip` archives are read with the standard library (`indexer/office.py`); old binary formats (`.xls`, `.doc`) and images are listed by name only. Sections that list their documents through a search table are read as well: every row becomes a short card (description, the other columns but the fiscal code and VAT number ones and those in `table_skip_columns`, the address of its detail page), and a table with at most `max_table_details` rows (default 300) is read in full, detail pages and attachments included. Cards do not count against `max_documents`. A bigger table named in `full_tables` (a list of `voceamt`) is read in full as well, for the registers whose content is only in the text of the acts (resolutions, decisions): the detail page of a row is read when the row is indexed, so the table is read over several nights within `max_documents` and `max_minutes`, and each row keeps its card until then. With `skip_repeated_attachments` (general, or for a section; turning it on for a section reads its documents again once) an attachment whose lines are mostly in the attachments read before it is left out: the «complete» copy these portals publish next to the signed original of an act. `--dry-run [--section N]` walks the sections and prints the documents to index without downloading or writing. `scripts/amt_sync.sh` is the cron wrapper (same lock as the other syncs; hard stop after `AMT_SYNC_TIMEOUT`, default 3 hours).

### Council sessions calendar (`scripts/council_sessions.py`)

"When was the last council session and when is the next one?" needs today's date and the list of convocations, two things the crawled page cannot give reliably (the page lists the sessions of several years and the year is only in the headings). Every hour `scripts.council_sessions` downloads the page configured in `crawl_extra.json` under `council.convocations_url`, parses the session links (`dd/mm/yyyy`, or `d month` with the year taken from the nearest "anno YYYY" heading or from the link address), and writes one known fact in `KNOWN_FACTS_DYNAMIC_FILE` (`data/facts/known_facts_dynamic.json`): last session held, next one convened (or "not yet published") and any later one already convened, each with its agenda and its kind when the link says it (question time, open session, extraordinary), the calendar of the current and the previous year, with a warning that the older dates belong to the previous year. The file has the format of `known_facts.json` plus an `id` per fact (`council-sessions`), so other jobs can add their own facts to it; the API checks its modification time once a minute and rereads it when it changes, no reload or restart needed. The job keeps the previous file when the page cannot be read or no session is found (exit 1 and 2). `--dry-run` prints the fact without writing, `--html <file>` parses a saved copy of the page. It runs as the sync account (started as root it drops privileges like the other sync scripts) and writes only `data/facts/`, which it creates.

### Events in progress and coming up (`scripts/events_calendar.py`)

"What is on this weekend?" cannot be answered by a search by similarity: no page says «questo weekend», and the crawled calendar pages are a snapshot of the last sync. Many tourism portals run on WordPress with The Events Calendar, whose public REST API (`/wp-json/tribe/events/v1/events`) lists the events with their dates, place and description. Every hour `scripts.events_calendar` asks the API configured in `crawl_extra.json` under `events.api_url` for the events that end today or later and start within `days_ahead` days (default 60), and writes them as the dynamic known fact `events-upcoming` in `KNOWN_FACTS_DYNAMIC_FILE`: for each event its title, dates (with the weekday; the hours when the calendar has them), place, cost, page and description (cut at `max_description` characters, default 4000), in order of start, plus how to read them (the dates of a season or festival are the whole period; the single dates are in the programme of the description) and the link to the calendar page (`events.calendar_url`). The fact is injected when the question is about events (eventi, manifestazioni, spettacoli, concerti, mostre, weekend, stasera…, or «settimana» together with «fare»/«succede»/«uscire»), and the prompt gives the model today's date with the day of the week. The job keeps the previous file when the API cannot be read (exit 1). `--dry-run` prints the fact without writing. Like the council job, it runs as the sync account and needs no lock.

### Calls for jobs open today (`scripts/recruitment_notices.py`)

"Are there any open competitions? I would like to work for the municipality" needs today's date and the period in which each call accepts applications. The transparency job indexes every call of the «Bandi di concorso» section as a passage (attachments included), but a search by similarity finds the calls that look like the question, not the ones open today. Every hour `scripts.recruitment_notices` reads the search table of the section configured in `crawl_extra.json` under `recruitment.voceamt` (portal and page from `amt`; the same request `amt_sync` makes, see above), sorts the calls by their validity dates and writes the dynamic known fact `recruitment-open`: the calls whose validity includes today with their page and the links of their detail page (the national recruitment portal, when the call is there), the ones announced for later, the ones closed in the last `closed_days` days (default 90, so that a closed call is not presented as open) and how to answer (list the open ones with deadline and link; when there is none say so and point to the section). The fact is injected when the question is about working for the administration (concorso, selezione, assunzione, lavorare, mobilità, graduatoria, candidatura…; «bando», «lavoro», «posto» alone are not enough). The dates of the table are what the office typed in «Inizio validità» and «Fine validità»: usually the period for applications, sometimes how long the page stays published. So for every open or announced call the job also reads the attachments of its detail page (the first three, until one speaks of the deadline) and quotes in the fact what the notice says about the deadline for applications and about who can apply, in the words of the notice; when the notice counts the days from its publication («30° giorno successivo alla pubblicazione») the date is worked out from the start of validity and the fact says whether it has passed. The text of the notice comes before the dates of the table, which the fact gives as the validity the site states; nothing is added that the notice does not say, and when no notice could be read the fact says the deadline is in the notice on the page. What each attachment says is kept by its fingerprint in `data/facts/recruitment_notices_cache.json`, so an attachment is downloaded once. The job keeps the previous file when the page cannot be read (exit 1) or has no table (exit 2). `--dry-run` prints the fact without writing. Like the other hourly jobs it runs as the sync account, writes only `data/facts/` and needs no sync lock.

### Alerts for today (`scripts/weather_alerts.py`)

"Are there any alerts for today?" needs today's date and the day each alert is about. The news sync indexes every alert the organisation publishes, but a search by similarity finds the alerts that look like the question (years of them, all alike), not the one for today: the answer was "no alert is in force" on a day with a wind alert published the afternoon before. Every 15 minutes `scripts.weather_alerts` reads the news sources of `crawl_extra.json` (`news.wordpress_api`, and the messages of `news.telegram` that are notices of their own: an alert extended to the next day is often posted only there), keeps the items of the last `days_back` days (default 10) whose title says they are an alert (`alerts.title_pattern`), works out the days each one is about from its title («per venerdì 13 novembre», «venerdì 18 e sabato 19 settembre», «da giovedì 27 a sabato 29 agosto», «fino a domenica 19 luglio»; an alert that names no day counts for the day it was published) and writes the dynamic known fact `alerts-today`: the alerts about today with their text and link, the ones about the next days, the ones of the past days (marked as not current), and how to answer. When no alert about today has been published the fact says exactly that, and that it does not mean there is none: the list holds what the organisation published, not what the authority issued (`alerts.authority`, `alerts.authority_url`, named in every answer together with 112). A prompt rule says the same for every answer: never "there are no alerts". The fact is injected when the question is about alerts or bad weather (allerta, meteo, maltempo, vento, mareggiata, temporale…). The job keeps the previous file when the sources cannot be read (exit 1). `--dry-run` prints the fact without writing. Like the hourly jobs it runs as the sync account, writes only `data/facts/` and needs no sync lock. Answers are cached for six hours: when the dynamic facts file changes the cache is emptied, so an answer given before an alert was published is not repeated after it.

### The latest news (`scripts/latest_news.py`)

"What is the latest news?" has no answer in a search by similarity: no article says «latest», and the answer was a list of the sections of the site with "I have no real-time access to the articles". Every 15 minutes `scripts.latest_news` reads the bulletin of `news.wordpress_api` and writes the dynamic known fact `news-latest`: the `count` most recent articles (default 10) with date, title, the beginning of the text and the link, newest first, and how to answer (list the first five or six with their date; never "I have no access to the news"). The fact is injected when the question has a word about news and a word about now («ultime notizie», «novità», «cosa è successo questa settimana»); «notizie sulla TARI» is left to the search. The job keeps the previous file when the bulletin cannot be read (exit 1). `--dry-run` prints the fact without writing. It runs as the sync account, writes only `data/facts/` and needs no sync lock.

### Tenders open today (`scripts/tender_notices.py`)

"Are there any tenders open now?" needs today's date and the deadline of each procedure: the search by similarity found a tender closed seven months before and "none with a later deadline" while two were open. Every hour `scripts.tender_notices` reads the pages of the «Bandi di gara e contratti» section configured in `crawl_extra.json` under `tenders.voceamt` (portal and page from `amt`), takes from each block the deadline it states («Scadenza presentazione offerte: 03/12/2026 ore 11:00») and writes the dynamic known fact `tenders-open`: the procedures whose deadline is today or later, with the address of their documents (the same source `amt_sync` indexes) and the procurement platform; the ones published in the last `undated_days` days that state no deadline; the ones closed in the last `closed_days` days (default 60), so that a closed tender is not presented as open; and how to answer. The fact is injected when the question is about tenders (gara, appalto, affidamento). The job keeps the previous file when the page cannot be read (exit 1) or lists no document (exit 2). `--dry-run` prints the fact without writing. Like the other hourly jobs it runs as the sync account, writes only `data/facts/` and needs no sync lock.

### Who heads each office (`scripts/office_heads.py`)

"Is Mr X still the head of the tax office?" was answered from the management plans of the past years, which name whoever held the post then: hundreds of passages carry the old name, while the page of the office, which names the head of today, did not come up in the search (58th for "who is the head of the tax office?"; the first 21 are considered). Once a day `scripts.office_heads` reads the pages that list the offices, configured in `crawl_extra.json` under `offices.index_urls` (every page of each list is followed), then the page of each unit, and writes the dynamic known fact `office-heads`: every unit with the names under its «Responsabile» heading, or the statement that the page names none, the kind of unit, the unit it belongs to when the page says so, the date the page was last updated and its address; and how to answer (the name the site gives today, without saying since when or what the person named in the question does now: the site does not say). The pages are those of the Italian municipal site template (one `<h2>` per section, the people as cards with an `<h3>`). Only the names in that section count: a page that names its head elsewhere (in a line of free text, or only among the people of the unit) is listed as naming none, so add the list of the areas to `index_urls` only if their pages fill that section. The fact is injected when the question has a word of the role (responsabile, capo, direttore, head) and a word of the units: a generic one (ufficio, servizio), a word of the name of a unit or of a head, a one-word keyword that `config/offices.json` gives for the page of a listed unit («tari» for the tax office), or a word of the `offices.aliases` of a listed unit. The aliases are the names people use for an office that its page does not carry: «chi è il responsabile del personale?» found no name because the office of the staff is called «Organizzazione e capitale umano» and its page never says «personale». They are written next to their unit («Ufficio di riferimento per: personale, risorse umane»), so that the model knows which office the question means, and a key that is not a listed unit is logged and left out; «responsabile del procedimento», «responsabile della protezione dei dati» and the like are other roles and do not count (`ignore_phrases`). The requests are `delay` seconds apart (default 5) and a 429 or a 503 is asked again after a wait, because the site refuses some tens of requests in a row. The list is never written in part: the job keeps the previous file when a page cannot be read or is not the page of a unit (exit 1) and when no unit is listed or none names a head (exit 2); a listed unit whose page is gone (404, 410) is left out. The fact is marked `links_checked`: every address in it is a page the run has read, so the API does not try those links again before giving the fact to the model (some forty requests at once to the same site). `--dry-run` prints the fact without writing. It runs as the sync account, writes only `data/facts/` and needs no sync lock.

### Figures of the transparency portal (`scripts/transparency_facts.py`)

"How much does the mayor earn?", "who is the anti-corruption officer?", "how many days does the municipality take to pay?", "how many employees does the municipality have?" have one answer each, in one document of the transparency portal that is published again every year. The search finds the document, but often an older version of it, and the figure is in the attachment rather than in the heading. Once a day the job reads the latest version of each of these documents (the administrators' pay table, the officer's page, the yearly payment-timeliness indicator with its quarters, the staff in service at the end of the year) and writes them as four dynamic known facts (`amt-pay`, `amt-rpct`, `amt-payments`, `amt-staff`) in `KNOWN_FACTS_DYNAMIC_FILE`. A subject whose document cannot be read keeps its previous fact. Configuration: the `amt_facts` key of `config/crawl_extra.json` (one `voceamt` per subject, optional `keywords`, `require_any` and `title`); `--dry-run` prints the facts, `--only <subject>` reads one.

### PDFs without searchable text (`scripts/pdf_quality_report.py`)

A document a public body publishes must be a PDF/A with searchable text (level «u» or «a»); a scan, or a file whose fonts have no Unicode map, is not, even when Zautte reads it with the OCR. The readers log those files in `PDF_QUALITY_FILE` (`record_pdf_quality` in `indexer/pdf_extractor.py`: the crawler's PDFs and the attachments of the transparency portal, with how they were read). Once a week this script mails the files of the last `--days` days (7) to `PDF_QUALITY_REPORT_TO` (default `FEEDBACK_NOTIFY_EMAIL`), grouped by site and by document, so the offices that publish them can be told; nothing is sent when the list is empty. It runs as root: the SMTP settings are in `.env`. `--dry-run` prints the mail.

### Votes of the council's latest session (`scripts/council_votes.py`)

"How did the last votes in the council go?" has its answer in the text of the resolutions: each one says who was present and how many voted for, against or abstained, often with the names. Once the resolutions are indexed in full (`full_tables` of the transparency portal) those lines are in the index, but the question names no resolution and the search does not bring them up. Once a day, after the nightly sync of the portal, this job reads the metadata of the index (it downloads nothing), keeps the passages of the configured sources where a vote is recorded, takes the resolutions of the latest session that has any and writes them as the dynamic known fact `council-votes` in `KNOWN_FACTS_DYNAMIC_FILE`: number, date, subject, page and the lines of the vote as they are written. The session of a resolution is the date of its row in the list. Configuration: the `council_votes` key of `config/crawl_extra.json` (`source_contains`, the substrings of the sources to read, e.g. `["voceamt=49"]`; `page_url`, the source of the fact; `vote_pattern`, `result_pattern` and `end_pattern`, the regular expressions of the line that opens the record of a vote, of what makes it a vote and of what follows it; `sessions`, default 1; `keywords`, `require_any`). Without `source_contains` the job does nothing. When no vote is found the previous fact is kept (exit 2). `--dry-run` prints the fact.

### Known facts to look at again (`scripts/known_facts_report.py`)

The pages the facts come from are read again every day by `scripts/known_facts_watch.py` (as the sync account, through `known_facts_watch.sh`; about a hundred requests a few seconds apart, to the sites named as `source` in the file of the facts, under the crawl's network policy). It keeps the main text of each page in `KNOWN_FACTS_WATCH_FILE` (`data/facts/known_facts_watch.json`) and records the pages that are gone (404 or 410 in two readings in a row: a «not found» answered once for a page that is there the day after is not reported), the ones whose text is no longer what it was when the facts that come from them were last edited (one open alert per page, with everything that changed since; it closes when one of those facts is edited, or the page goes back to what it said), the ones not read for three runs in a row (a request that fails on the network, a timeout or a connection not made, is tried once more after half a minute, five times a site at most in a run, so that a site that answers one time in two is not reported every few days) and what a fact asked to look for with `watch`. The first reading of a page reports nothing: it is what later readings are compared with. Run it at an hour when no sync is crawling the same sites (the site answers 429 to too many requests a minute); the report of the morning after counts as new what dates from that day or the day before. Lines that change by themselves are left out with the `facts_watch` key of `config/crawl_extra.json` (`{"ignore_lines": ["^Numero accessi"], "delay": 5}`); a fact whose source changes every day says `"watch": false`. A site whose pages show, next to the article, a column that changes by itself (the latest news: every new one would report all the facts taken from that site) names where the article is, as a CSS selector for each host: `"content": {"news.example.org": "h1.entry-title, .entry-content"}`; only the text of those elements is compared (the whole main text when the selector finds nothing). When a selector is added or changed the pages of that site are cut in another way: their next reading reports nothing and becomes what later readings are compared with, so an alert open on one of them is closed (look at it first). `--dry-run` reads the pages and writes nothing.

A known fact may carry an end date (`expires`, the last day it is used) and a date to check it again (`review_by`; see [How it works](how-it-works.md)). Once a day this script reads `config/known_facts.json` and mails to `KNOWN_FACTS_REPORT_TO` (default `FEEDBACK_NOTIFY_EMAIL`) the facts that have expired (the API no longer uses them: remove or rewrite them), the ones that expire or are to be checked within `KNOWN_FACTS_REPORT_DAYS` days (7), the checks that are overdue and the dates that are not dates; from the file of the watch job, the pages that are gone, changed (with the lines added and taken out) or not read, each until the fact that comes from that page is edited; the watch job itself, when it has not read the pages for two days; and the dynamic facts no job has written for `KNOWN_FACTS_STALE_DAYS` days (3; 0 = not checked), because a job that can no longer read its page keeps its last fact. It keeps no state: a mail goes out on the days something happens to a fact (it enters the list, tomorrow is its last day, it expired yesterday, its check is due today), every day while a date is mistyped, and every Monday while a fact is expired or a check is overdue; on the other days nothing is sent. It runs as root: the SMTP settings are in `.env`, and it reads only the installation's own file. `--dry-run` prints the mail, `--force` writes it also on a day without news, `--today YYYY-MM-DD` shows what would be sent on another day.

With `KNOWN_FACTS_DRAFT_MAX` above 0 the report also asks the model what to change in the facts of the pages that changed (`scripts/known_facts_draft.py`): the model that answers the questions (`LLM_PROVIDER`; not Ollama) receives the fact, the lines added and taken out and the page as it is now, and says whether the fact still holds and which sentences to replace. The proposal is printed in the mail under the page and nothing is applied: it can be wrong, and the page is text from the web. Each proposal is a paid request (roughly the cost of one answer), asked only for the items that are new that day and at most `KNOWN_FACTS_DRAFT_MAX` a mail; `--drafts N` asks for them also with `--dry-run`. The tokens are logged by the job, not counted in the statistics of the API.

Only the cron wrappers (`incremental_sync.sh`, `full_sync.sh`, `news_sync.sh`, `acts_sync.sh`, `amt_sync.sh`) take the lock (`/var/db/zautte-sync/sync.lock`, or `/var/run/chatbot-sync.lock` when that folder does not exist). The wrappers also stop a run that takes too long (`timeout`, then the lock is released): `SYNC_TIMEOUT` seconds, by default 25 minutes for the news, 30 for the acts, 16 hours for the incremental sync and 40 hours for the full one; set it in the cron line to change it. When another sync holds the lock, the news, acts and transparency jobs skip their run (the next one is close), the full sync waits up to 12 hours and the incremental one up to 3 (`SYNC_LOCK_WAIT` seconds). They also cap the memory of the job (`ulimit -v`, `SYNC_MAX_VMEM_KB`, default 24 GiB; 0 lifts it): a hostile document that makes a parser blow up ends the job, not the API. Two syncs writing the store at the same time can corrupt it, so run manual syncs under the same lock:

```sh
LOCK=/var/db/zautte-sync/sync.lock; [ -d /var/db/zautte-sync ] || LOCK=/var/run/chatbot-sync.lock
lockf -t 0 $LOCK venv/bin/python -m scripts.sync <mode>
```

During long runs the vector store is saved to disk every 30 minutes (checkpoint) and at the end.

### `/etc/crontab` — production schedule

The sync jobs download and parse documents from the Internet, so they should not run as root: they run as the account `zsync` (see [Running the sync jobs without root](#running-the-sync-jobs-without-root)). The watchdog and the log rotation stay root. In production they run from `/etc/crontab`:

```
# minute hour mday month wday who  command
*        *    *    *     *    root /opt/chatbot/scripts/watchdog.sh
0        2    *    *     *    root  /opt/chatbot/scripts/backup_vectorstore.sh
37       2    *    *     1    zsync /opt/chatbot/scripts/incremental_sync.sh >/dev/null 2>&1
0        3    1    *     *    zsync /opt/chatbot/scripts/full_sync.sh >/dev/null 2>&1
*/15     *    *    *     *    zsync /opt/chatbot/scripts/news_sync.sh >/dev/null 2>&1
50       7,14 *    *     *    zsync /opt/chatbot/scripts/acts_sync.sh >/dev/null 2>&1
40       3    *    *     *    zsync /opt/chatbot/scripts/amt_sync.sh >/dev/null 2>&1
7        *    *    *     *    zsync /opt/chatbot/scripts/council_sessions.sh >>/var/log/chatbot-sync.log 2>&1
12       *    *    *     *    zsync /opt/chatbot/scripts/events_calendar.sh >>/var/log/chatbot-sync.log 2>&1
17       *    *    *     *    zsync /opt/chatbot/scripts/recruitment_notices.sh >>/var/log/chatbot-sync.log 2>&1
4-59/15  *    *    *     *    zsync /opt/chatbot/scripts/weather_alerts.sh >>/var/log/chatbot-sync.log 2>&1
9-59/15  *    *    *     *    zsync /opt/chatbot/scripts/latest_news.sh >>/var/log/chatbot-sync.log 2>&1
22       *    *    *     *    zsync /opt/chatbot/scripts/tender_notices.sh >>/var/log/chatbot-sync.log 2>&1
42       5    *    *     *    zsync /opt/chatbot/scripts/transparency_facts.sh >>/var/log/chatbot-sync.log 2>&1
37       13   *    *     *    zsync /opt/chatbot/scripts/office_heads.sh >>/var/log/chatbot-sync.log 2>&1
30       6    *    *     1    root  cd /opt/chatbot && venv/bin/python -m scripts.pdf_quality_report >>/var/log/chatbot-sync.log 2>&1
20       14   *    *     *    zsync /opt/chatbot/scripts/known_facts_watch.sh >>/var/log/chatbot-sync.log 2>&1
20       7    *    *     *    root  cd /opt/chatbot && venv/bin/python -m scripts.known_facts_report >>/var/log/chatbot-sync.log 2>&1
25       7    *    *     *    zsync /opt/chatbot/scripts/council_votes.sh >>/var/log/chatbot-sync.log 2>&1
#15      2    *    *     *    root cd /opt/chatbot && venv/bin/python -m scripts.purge_logs >/dev/null 2>&1
50       *    *    *     *    root  cd /opt/chatbot && venv/bin/python -m scripts.offsite_backup hourly >/dev/null 2>&1
30       4    *    *     *    root  cd /opt/chatbot && venv/bin/python -m scripts.offsite_backup nightly >/dev/null 2>&1
0        5    *    *     *    root  cd /opt/chatbot && venv/bin/python -m scripts.offsite_backup documents >/dev/null 2>&1
15       1    *    *     0    root  cd /opt/chatbot && venv/bin/python -m scripts.offsite_backup weekly >/dev/null 2>&1
```

Applications to the pilot (`POST /apply`) are listed and decided in the restricted area (card "Volunteer applications", also from a phone) or with `venv/bin/python -m scripts.applications` (`--accept <id>` creates the account and sends the invitation, `--reject <id>` marks it as not selected, `--all` shows every one). One email has at most one application to decide: a second form from the same email is not recorded while the first waits, nor when the email already has an account; after a rejection it arrives as a new application. `purge_logs` also drops the expired entries of the logout revocation list (`revoked_tokens.json`). Accounts that stopped asking questions are not removed by themselves: `venv/bin/python -m scripts.inactive_users --days 180` lists them (a new account carries a `created` date; one without it and without any question is listed apart and never removed) and `--remove` deletes them after asking.

The last line is commented out on purpose: `purge_logs` deletes data for good, so turn it on (and try `--dry-run` first) only when the retention periods (`RETENTION_*_DAYS`) have been agreed with the data protection officer and written in the privacy notice. Until then nothing is deleted automatically (the statistics expire by themselves, see `RETENTION_STATS_DAYS`).

| Schedule                       | Script                  | Description |
|--------------------------------|-------------------------|-------------|
| every minute                   | `watchdog.sh`           | Restarts the API if it is down or unresponsive; reloads or restarts it when a sync asks for it |
| 02:00 every night              | `backup_vectorstore.sh` | Compressed vector store backup |
| every hour (minute 50), 04:30 and 05:00 every night, 01:15 every Sunday | `offsite_backup` | Off-site copies: people data every hour, system and application every night, new documents every night, index and programs every Sunday (see [Off-site backup](#off-site-backup)) |
| 02:37 every Monday             | `incremental_sync.sh`   | Incremental sync; waits up to 3 hours for the lock (`SYNC_LOCK_WAIT` seconds). Not at a minute when the news sync starts: at 02:30 the news sync took the lock first and the weekly sync was skipped every time |
| 03:00 on the 1st of each month | `full_sync.sh`          | Full sync; waits up to 12 hours for the lock, output in `/var/log/chatbot-full.log` |
| every 15 minutes               | `news_sync.sh`          | New articles and site news with their attachments; hot reload of the API; skipped while another sync holds the lock |
| 07:50 and 14:50 every day      | `acts_sync.sh`          | Registers of acts (resolutions) → one passage per act and the «latest acts» fact; hot reload of the API when something changed; skipped while another sync holds the lock |
| 03:40 every night              | `amt_sync.sh`           | Amministrazione trasparente of a Nuvola portal: new and changed documents with the text of their PDFs, at most 200 documents or 150 minutes a night; hot reload of the API when something changed; skipped while another sync holds the lock |
| every hour (minute 7)          | `council_sessions.sh`   | Calendar of the council sessions from the convocations page → dynamic known fact; writes only `data/facts/`; own lock (skipped while the previous run is still going), memory ceiling and a 10-minute limit (`HOURLY_JOB_TIMEOUT`), since the page is not ours |
| every hour (minute 12)         | `events_calendar.sh`    | Events in progress and coming up from the events calendar API → dynamic known fact; writes only `data/facts/`; own lock, memory ceiling and time limit as above |
| every hour (minute 17)         | `recruitment_notices.sh` | Calls for jobs open today from the «Bandi di concorso» table of the transparency portal → dynamic known fact; writes only `data/facts/`; own lock, memory ceiling and time limit as above |
| every 15 minutes (from minute 4) | `weather_alerts.sh`   | Weather and civil protection alerts about today, the next days and the past days from the news sources → dynamic known fact; writes only `data/facts/`; own lock, memory ceiling and time limit as above |
| every 15 minutes (from minute 9) | `latest_news.sh`      | The latest articles of the news bulletin → dynamic known fact; writes only `data/facts/`; own lock, memory ceiling and time limit as above |
| every hour (minute 22)         | `tender_notices.sh`     | Tenders with offers still open today from the «Bandi di gara e contratti» pages of the transparency portal → dynamic known fact; writes only `data/facts/`; own lock, memory ceiling and time limit as above |
| 05:42 every night              | `transparency_facts.sh` | Figures of the transparency portal (administrators' pay, anti-corruption officer, payment-timeliness indicator, staff in service) → four dynamic known facts; writes only `data/facts/` |
| 13:37 every day                | `office_heads.sh`       | Who heads each office, from the pages of the site that list the offices and the page of each one → dynamic known fact, at an hour when no sync is crawling the same site; writes only `data/facts/`; own lock, memory ceiling and a 20-minute limit (`OFFICE_HEADS_TIMEOUT`), the requests being a few seconds apart |
| 07:25 every day                | `council_votes.sh`      | How the council voted in its latest session, from the resolutions already in the index → dynamic known fact; downloads nothing, writes only `data/facts/`; own lock, memory ceiling and time limit as above |
| 14:20 every day                | `known_facts_watch.sh`  | Reads again the pages the known facts come from and records the ones gone, changed or not read (told by the report of the morning after); writes only `data/facts/`; own lock, memory ceiling and time limit as above |
| 07:20 every day                | `known_facts_report`    | The known facts whose end date or check date is near or past, the mistyped dates, the source pages gone or changed, the dynamic facts no job writes any more → one mail to who keeps the facts, only on the days something happens and every Monday while something is overdue |
| 06:30 every Monday             | `pdf_quality_report`    | The PDFs read in the week without searchable text (scans, fonts without a Unicode map) → one mail to the address that reports them to the offices, to have them published again as PDF/A |

Two jobs of `scripts/cron_setup.sh` below are **not** in the production crontab: `sync inbox` is run by hand after dropping documents into `data/inbox/` (nobody does that continuously, and run as root it restarts the API like the other syncs), and `purge_logs` stays off until the retention periods are approved by the data protection officer (try it with `--dry-run`; to enable it add `15 2 * * * root cd /opt/chatbot && venv/bin/python -m scripts.purge_logs >/dev/null 2>&1`).

`sync.py` also prints its log to stdout: without `>/dev/null`, cron tries to mail it and, with no local mailer, the job ends with exit 120.

### `scripts/cron_setup.sh`

An alternative for installations that run the service as a dedicated `chatbot` user (production does not: it uses the `/etc/crontab` above). The script (run it as root: `crontab -u` requires it) adds to the crontab of the user `chatbot` the incremental and full sync above, plus:

| Schedule                          | Command      | Description |
|-----------------------------------|--------------|-------------|
| every 30 min, 08:00–18:30 Mon–Fri | `sync inbox` | Processes inbox documents (no lock). As user `chatbot` it cannot leave the restart request for the watchdog, so the new documents are served only after the next API restart |
| 02:15 every day                   | `purge_logs` | Applies the log retention periods |
| 04:00 every Sunday                | `find … -size +10M` | Compresses logs larger than 10 MB in `/var/log/chatbot/` |

The script predates the `zsync` account: prefer the `/etc/crontab` lines above, with `zsync`, for the syncs.

Logs: the API writes to `/var/log/chatbot.log` (each question appears only as its 12-character id, `Question a1b2c3d4e5f6 | 36 characters | lang=it | chunks=7 | provider=claude`, never as text); sync, watchdog and backup events go to `/var/log/chatbot-sync.log`; the full sync also writes `/var/log/chatbot-full.log` (rotated by newsyslog). Every log sits directly in `/var/log`, which only root writes: never put a log that a root job writes, or that root's newsyslog rotates, in a folder the sync account owns (on FreeBSD the owner of the folder could redirect it through a link). The folder `/var/log/chatbot/` of earlier versions is no longer used.

### Vector Store Backup

`scripts/backup_vectorstore.sh` creates a compressed archive every night at 02:00:

```
data/backups/vectorstore_20260408_020000.tar.gz
```

Keeps the last **7 days** of backups, removing older ones automatically. The job runs as root and the folder `data/backups` is root-only (`700`): the sync account, which owns the live index, cannot touch the archives, so a bug or a compromise of a sync cannot wipe index and backups together.

**Restore:**

```sh
cd /opt/chatbot
tar -xzf data/backups/vectorstore_YYYYMMDD_HHMMSS.tar.gz -C data/
chown -R zsync:zsync data/vectorstore   # the sync account must be able to rewrite it
service chatbot restart
```

### Off-site backup

The vector store backup above stays on the same disk. `scripts/offsite_backup.py` sends dated archives to
another machine with `sftp`, so that a new server can be rebuilt identical to the lost one. The backup
space needs only `put` and `mkdir`: it may refuse rename and delete (a write-only space is safer, since a
compromised Zautte cannot destroy its backups), so the job never rewrites or deletes anything there and
**old archives are removed by the backup server** (for example `find <dir> -mtime +60 -delete` every night
for two months of history).

Settings in `.env`: `OFFSITE_BACKUP_TARGET` (an ssh host, or a `Host` alias of root's `~/.ssh/config` with
the key and the pinned host key; empty = off), `OFFSITE_BACKUP_DIR` (folder on the backup server),
`OFFSITE_BACKUP_TMP` (where each archive is prepared, default `data/offsite_tmp`; the largest is about
2 GB), `OFFSITE_BACKUP_REPORT_TO` (failures and the weekly summary, default `FEEDBACK_NOTIFY_EMAIL`).
The archives are not encrypted: the backup space must be as protected as the server itself.

| Mode | Folder | Content | When |
|------|--------|---------|------|
| `hourly` | `orari/` | `data/*.json`, `data/*.jsonl` (users, questions, feedback, survey, applications…), `data/facts`, `data/inbox`, `.env`, `.env.sync` | every hour |
| `nightly` | `notte/` | `/etc`, `/usr/local/etc`, `/boot/loader.conf`, `/root/.ssh`, `/home/*/.ssh`, `/var/db/zautte-sync`, the lists in `/var/db/zautte-backup/meta` (FreeBSD version, packages, locked packages, `gpart backup` of every disk, swap, network, enabled services), the application without `venv`, `deploy_backups` and logs, plus the people data | every night |
| `weekly` | `settimana/` | `*-indice`: `data/vectorstore` and `data/crawl_cache` without old copies, taken under the sync lock; `*-programmi`: `venv`, the Ollama models (home of the `ollama` account) and the installed Ollama package (a newer Ollama computes different vectors) | Sunday |
| `documents` | `documenti/` | `data/documents` changed since the last complete run, in uncompressed parts of about 2 GB (`-p001`, `-p002`…); an interrupted run resumes without sending again the parts already sent | every night |

Each archive is followed by `<name>.sha256`, written only after the size on the server matched: an
archive without it is an interrupted upload, to ignore. Events go to `/var/log/zautte-offsite.log`. Each
mode has its own lock and scratch folder; `all` runs the four modes in a row (first run, then use
`--mail` to get the outcome by e-mail).

Setup (as root): create a key (`ssh-keygen -t ed25519 -N "" -f /root/.ssh/id_ed25519_backup`), have its
public half added to the backup account, write the `Host` alias with `IdentityFile`,
`StrictHostKeyChecking yes` and a `UserKnownHostsFile` holding the backup server's key (checked against
its fingerprint), set the variables above, run `venv/bin/python -m scripts.offsite_backup all --mail`,
then add the four cron lines of the production schedule and `/var/log/zautte-offsite.log` to newsyslog.

**Restoring a whole server** (when the virtual machine itself cannot be restored from the hypervisor,
which is faster):

1. Fetch the archives with `sftp`: the latest `notte/`, the latest `settimana/*-indice` and
   `*-programmi`, **every** `documenti/` part (the first complete run and the later nights) and the latest
   `orari/`. Check them: `for f in *.sha256; do [ "$(sha256 -q "${f%.sha256}")" = "$(cut -d' ' -f1 "$f")" ] || echo "BAD $f"; done`.
2. Install the same FreeBSD version (`var/db/zautte-backup/meta/freebsd-version.txt` in the `notte`
   archive), with the disks of `gpart-*.txt` (`gpart restore -F <disk> < gpart-<disk>.txt`, then `newfs`
   and the mount points of `etc/fstab`), and the same address (`ifconfig.txt`).
3. `tar -xpf notte/<latest>.tar.zst -C /` (configuration, accounts, keys, cron, pf, the application),
   then `pwd_mkdb -p /etc/master.passwd`, and create the home folders of the accounts.
4. Packages: `pkg install $(cat /var/db/zautte-backup/meta/pkg-prime.txt)` without `ollama`, then
   `tar -xpf settimana/<latest>-programmi.tar.zst -C /`, `pkg add /var/db/zautte-backup/pkg/ollama-*.pkg`
   and `pkg lock -y ollama`.
5. Data: `tar -xpf settimana/<latest>-indice.tar.zst -C /`, every `documenti/*.tar` in name order
   (`for f in $(ls documenti/*.tar | sort); do tar -xpf "$f" -C <parent of data/documents>; done`), and
   last `tar -xpf orari/<latest>.tar.zst -C /` (the newest people data). If `data` was a link to another
   disk, recreate it (`ln -s <real data folder> /opt/chatbot/data`).
6. `service ollama start`, `service chatbot start`, wait for `GET /health`, ask a test question. The
   syncs bring the index up to date by themselves (news within 15 minutes, the rest at their next run).

### Watchdog

`scripts/watchdog.sh` runs every minute from `/etc/crontab`:

- if `/var/run/chatbot.maintenance` exists (created by `service chatbot stop`, removed by `service chatbot start`) it does nothing
- if the daemon in `/var/run/chatbot.pid` is not running, it runs `service chatbot start`
- if it is running but `GET http://127.0.0.1:8000/health` does not return `"status":"ok"` within 10 seconds, it kills the daemon and the uvicorn processes (`kill -9`) and starts the service again (not in the first 5 minutes after a start, while the index loads)
- if a `restart` file exists in `/var/db/zautte-sync/` (left by a sync job that is not root) it removes it and runs `service chatbot restart`
- if a `reload` file exists and the API is healthy, it removes it and calls `POST /admin/reload` with `ADMIN_API_KEY` read from `/opt/chatbot/.env`

Only one run at a time (`lockf` on `/var/run/zautte-watchdog.lock`): if a run is still going, the next ones exit at once. The watchdog uses port 8000 and `/var/db/zautte-sync` whatever `API_PORT` and `SYNC_CONTROL_DIR` say: keep the defaults.

Events go to `/var/log/chatbot-sync.log`. The watchdog is also what brings the API back after every sync.

---

## System Service (FreeBSD)

### Installation

```sh
# Copy the rc.d script
cp /opt/chatbot/scripts/chatbot_rcd /usr/local/etc/rc.d/chatbot
chmod +x /usr/local/etc/rc.d/chatbot
chmod +x /opt/chatbot/start.sh      # executed by the rc.d script

# Enable the service. chatbot_user is required: create the service account first
# (see "Running as an unprivileged user" below), the script does not start as root
sysrc chatbot_enable=YES chatbot_user=zautte

# Start
service chatbot start
```

The script expects the project in `/opt/chatbot` and starts after the `ollama` rc service.

### Management Commands

```sh
service chatbot start    # start
service chatbot stop     # stop
service chatbot restart  # restart
service chatbot status   # status
```

The `scripts/chatbot_rcd` script (runs as root, and starts the API as the user in `chatbot_user`, see [Running as an unprivileged user](#running-as-an-unprivileged-user)):
- does not export `/opt/chatbot/.env`: `config/settings.py` loads it with `python-dotenv` when each process starts, so a `.env` change takes effect at the next API start (`service chatbot restart`, or the watchdog restart after a sync)
- starts `/opt/chatbot/start.sh` with `daemon(8)`: daemon PID in `/var/run/chatbot.pid`, stdout/stderr to `/var/log/chatbot.log`, reopened on `SIGHUP` (`-H`) when newsyslog rotates it
- `start.sh` runs one uvicorn process (`python -m api.serve api.main:app`, one worker) listening on port `API_PORT` (8000) on the addresses of `API_HOST` (`.env`; default `127.0.0.1,::1`, local only; set `API_HOST=0.0.0.0,::` when a proxy on another host connects, and restrict the port with the firewall); scripts that look for the API process (`scripts/sync.py`, `scripts/watchdog.sh`, this rc.d script) match `api.main:app`
- `daemon` runs without `-r`: after a crash, or after a sync kills uvicorn, the watchdog restarts the service within a minute
- `stop` creates `/var/run/chatbot.maintenance` (the watchdog then leaves the service down) and `start` removes it; `status` checks the PID with `kill -0`

### Running as an unprivileged user

The API listens on the Internet, so it should not run as root: without `chatbot_user` (or with `root`) the rc script refuses to start, unless `chatbot_allow_root="YES"` is set. Create a dedicated account and tell the rc script to use it:

```sh
pw useradd zautte -d /nonexistent -s /usr/sbin/nologin -c "Zautte service"
sysrc chatbot_user=zautte

chown -R root:wheel /opt/chatbot && chmod -R go-w /opt/chatbot  # code: nobody but root can change it
chown root:zautte /opt/chatbot/.env && chmod 640 /opt/chatbot/.env   # read by the service, changed only by root
# every directory above data/ must be traversable by the account (chmod o+x)
chown root:zautte /opt/chatbot/data && chmod 1770 /opt/chatbot/data   # the account writes in it but, with the sticky bit, cannot rename or delete what root owns
find /opt/chatbot/data/ -maxdepth 1 -type f -exec chown zautte:wheel {} +
chgrp zautte /var/log/chatbot-sync.log                           # read by /crawl-history (setup_sync_user.sh below makes it zsync:zautte)
```

### Running the sync jobs without root

`scripts/setup_sync_user.sh` (run once as root, idempotent) creates the account `zsync` and the group `zdata` (both the API account and `zsync` belong to it, so both can create files in `data/`; the sticky bit keeps each from touching the other's). `zsync` owns only what the sync writes: `vectorstore`, `crawl_cache`, `documents`, `inbox`, `backups`, and its two logs (`/var/log/chatbot-sync.log`, `/var/log/chatbot-full.log`: files in root's `/var/log`, not a folder of its own). It reads `.env.sync`, which `scripts/make_sync_env.py` builds from an allowlist of the settings the jobs need (`CRAWL_*`, `OLLAMA_BASE_URL`, `OLLAMA_EMBED_MODEL`, `OLLAMA_MODEL`, `SITE_NAME`, `SITE_URL`, `MIGRATED_DOMAINS`, `INSTANCE_DIR`, `API_PORT`, `SYNC_CONTROL_DIR`), read with the application's own `.env` parser: no API, admin, SMTP or provider secret can reach it (the wrappers select it with `ZAUTTE_ENV_FILE`; summary emails are therefore sent only when the job runs as root), so a flaw in a PDF or Office parser reaches neither the API nor its secrets. Edit `.env.sync` again when `.env` changes (run the script again).

Since `zsync` can neither signal the API nor use its admin key, `scripts/sync.py` leaves an empty request file (`reload` or `restart`) in `/var/db/zautte-sync/`; the root watchdog looks for it every minute, removes it, and reloads the index (`POST /admin/reload`) or runs `service chatbot restart`. The sync lock lives in the same folder. Start the manual syncs as that account, under the same lock:

```sh
su -m zsync -c 'cd /opt/chatbot && lockf -t 0 /var/db/zautte-sync/sync.lock venv/bin/python -m scripts.sync <mode>'
```

Change the user of the sync lines in `/etc/crontab` to `zsync` and put `zsync:zautte` on `chatbot-sync.log` in the newsyslog configuration (`scripts/newsyslog-chatbot.conf`). Started as root, `scripts.sync`, `reembed`, `cleanup_index`, `inbox_indexer` and `indexer.indexer` become `zsync` first (`SYNC_USER` names another account), before `.env` is read, and use `.env.sync`: root never writes in the folders of the sync account, and the API is restarted or reloaded through the request files. Without that account they stop with an error (parsing Internet documents as root is what the account avoids); `ALLOW_ROOT_SYNC=1` in the environment runs them as root anyway, with a warning. Take the lock as `zsync` too: `su -m zsync -c '… lockf -t 0 $LOCK …'`. The watchdog honours a `restart` request at most once every 10 minutes and a `reload` every 2, and ignores a request that is not a regular file.

What the account owns is only what the API writes: the `.env`, and the files directly in `data/` (statistics, logs of questions, feedback, users). The code, the vector store, the downloaded documents and the inbox stay owned by root and are read-only for it; the folder `data/` itself belongs to root (group `zautte`, mode 1770) and has the sticky bit, so the account cannot rename or replace the root-owned folders inside it (`vectorstore`, `crawl_cache`, `documents`, `inbox`) that the root cron jobs write to. `purge_logs` and `adduser`, when started as root, switch to the owner of the data files before touching them (`api/privdrop.py`). The `daemon(8)` supervisor stays root (it owns the pid file and the log), and the watchdog stays root. The sync jobs do not (see the previous section). Deploying code now needs root.

### Log Rotation

Copy the newsyslog configuration:

```sh
cp /opt/chatbot/scripts/newsyslog-chatbot.conf /etc/newsyslog.conf.d/chatbot.conf
```

Rotation configured:

| File                        | When                  | Kept                 | Compression |
|-----------------------------|-----------------------|----------------------|-------------|
| `/var/log/chatbot.log`      | every day at midnight | 90 files (90 days)   | bzip2 (J)   |
| `/var/log/chatbot-sync.log` | above 100 MB          | 14 files             | bzip2 (J)   |
| `/var/log/chatbot-full.log` | above 10 MB           | 6 files              | bzip2 (J)   |

`/var/log/chatbot.log` holds the client IP addresses (uvicorn access log), so it is kept for 90 days and then deleted (change the file count in `scripts/newsyslog-chatbot.conf` to match the retention in your privacy notice). newsyslog sends `SIGHUP` to the daemon in `/var/run/chatbot.pid`, which reopens the file; the service must have been started by the rc.d script with `-H` .

---

### Host Hardening

Measures recommended for the machine that runs Zautte (the real addresses and networks belong in your own configuration, not in the repository):

- **Firewall (pf)**: block incoming traffic except SSH and the API port from the management networks and the API port from the load balancer, and allow ping and the ICMPv6 messages IPv6 needs. Outbound traffic is allowed per account (pf matches the owner of the socket): the API account may only reach HTTPS (the model's API), SMTP submission and the resolvers; the sync account HTTP, HTTPS, SMTP submission and the resolvers; `ntpd` NTP and DNS; root and the administrator everything; the Ollama account and any other account nothing (Ollama serves local models; to download one, uncomment its rule while the download runs). A flaw in a service, or a dependency that calls home, cannot reach other hosts. Template in `scripts/pf.conf.example`; reload with `pfctl -f /etc/pf.conf` (open connections are kept) and look for `block out` in `/var/log/pflog` after a change.
- **syslogd** without a network socket (`syslogd_flags="-ss"`, UDP 514 closed).
- **sysctl** (`/etc/sysctl.conf`), as bsdinstall's hardening options: `security.bsd.unprivileged_read_msgbuf=0`, `security.bsd.unprivileged_proc_debug=0`, `security.bsd.hardlink_check_uid=1`, `security.bsd.hardlink_check_gid=1`, `kern.randompid=1` (reading it back returns the random modulus, not 1), `net.inet.tcp.blackhole=2`, `net.inet.udp.blackhole=1`, `net.inet.ip.random_id=1`, `net.inet.icmp.drop_redirect=1`, `net.inet6.icmp6.rediraccept=0`. `security.bsd.see_other_uids` stays at 1 so the API and sync processes can be checked without root.
- **NTP**: `ntpd_enable=YES`, `ntpd_sync_on_start=YES`.
- **Single-user mode** asking for the root password (`console … insecure` in `/etc/ttys`).
- **Permissions**: `data/` and the backup directory `750`, files with questions and users (`users.json`, `usage.jsonl`, `answers.jsonl`, `notices.jsonl`, `feedback.jsonl`, …) `640`, every copy of `.env` `600`, no old `.env` copies under the application directory.
- **API**: `/docs` and `/openapi.json` off (`API_DOCS=false`, the default).
- **Privileges and SSH**: run the service and the syncs with the least privileges that work, keep the code and the scripts that a privileged account runs owned by that account, and prefer SSH keys to passwords.

## Monitoring and Evaluation

### Health Check

```sh
curl http://127.0.0.1:8000/health                          # status, LLM provider, uptime
curl -H "X-Admin-Key: <key>" http://127.0.0.1:8000/health  # + chunks, last indexing, gaps, feedback, token costs
```

### Maintenance mode (model provider unavailable)

When the model provider refuses to serve at all (API credit exhausted, key not valid or without permission, payment required), `api/maintenance.py` puts the chat in maintenance mode on its own: `/chat` and `/chat/stream` answer `503` with a neutral "service under maintenance" text for `MAINTENANCE_HOLD_SECONDS` (default 600) without calling the model, then the next question tries the model again; a success closes the incident, a failure renews the hold. Visitors never see the cause: the public `/health` only says `"maintenance": true`, the widget shows the notice when the chat opens and after a question.

- **Alert**: an e-mail to `MAINTENANCE_ALERT_EMAIL` (default `FEEDBACK_NOTIFY_EMAIL`) when the mode starts, at most once an hour while it lasts, and one when the service is back. The log carries `Maintenance mode started (model provider unavailable): <cause> — <provider message>`.
- **Check**: `curl -H "X-Admin-Key: <key>" http://127.0.0.1:8000/health` → `maintenance_info` (`active`, `since`, `reason`); the restricted area shows the same in its "Maintenance" row.
- **To end it**: fix the cause (top up the credit in the provider's console, fix the key); nothing to restart, the mode ends by itself at the next successful answer. A restart also clears it (the state is in memory).
- Not the same thing as `/var/run/chatbot.maintenance`, the flag that `service chatbot stop` leaves for the watchdog.

### Changing the model provider

The provider is chosen once, at start: `LLM_PROVIDER` in `.env` (`ollama`, `claude`, `bedrock` or `openai`) with the settings of that provider (see [Configuration](configuration.md)), then `service chatbot restart`. Nothing else changes: the search, the known facts, the masking and the logs stay the same, and the rewrite of follow-up questions uses the same provider (`CLAUDE_REWRITE_MODEL`, `BEDROCK_REWRITE_MODEL` or `OPENAI_REWRITE_MODEL`).

- **Try it first on real questions**: with `SHADOW_OPENAI=true` an OpenAI-compatible model answers in the background next to the one in service, and the restricted area compares the two (see [Privacy and Security](privacy-and-security.md)). Once `LLM_PROVIDER=openai`, the comparison stops by itself: the model in service and the one under comparison would be the same.
- **Check after the restart**: the admin `/health` shows `llm_provider` and `llm_model`; ask one question as a test user and then a follow-up (which goes through the rewrite); each question has its line `Question … | provider=<name>` in `/var/log/chatbot.log`, and the requests for the answers go only to the new provider's host.
- **What else uses it**: the proposals of the known-facts report (`KNOWN_FACTS_DRAFT_MAX`) are written by the same provider.
- **Limits of the new provider**: with `openai`, only the answers HTTP 401, 402 and 403 put the chat in maintenance mode (previous section): key not valid, payment required (what some providers answer when the credit or a daily cap runs out), key without permission. A limit answered otherwise, such as 429, is not maintenance: each question gets an error until the limit passes. Check how the provider signals its limits.
- **Going back**: keep a copy of `.env` and the old provider's key until the new one has run for a while; to go back, put the old `LLM_PROVIDER` line back and restart.
- **Texts that name the provider**: the privacy notice (recipients, transfers outside the EU, how long the provider keeps the data), `widget/come-funziona.html` and any known fact that says which model writes the answers must be updated at the same time.

### Vector Store Statistics (admin)

```sh
curl -H "X-Admin-Key: <key>" http://127.0.0.1:8000/stats
```

### Content Gaps (admin)

```sh
curl -H "X-Admin-Key: <key>" http://127.0.0.1:8000/gaps
```

Shows the latest unanswered or weakly answered questions. Use them to identify topics to add to the site, documents to upload to the inbox, or known facts to write.

### Negative Feedback

```sh
venv/bin/python -m scripts.feedback_open             # open 👎 reports
venv/bin/python -m scripts.feedback_open --details   # only reports with a comment or links
```

The same reports are in the restricted admin area, with a "Resolve" button (`POST /feedback/resolve`).

### Deleting questions on request

When someone asks for their questions to be deleted, `scripts/forget.py` removes them from `usage.jsonl`, `answers.jsonl`, `shadow.jsonl`, `notices.jsonl`, `gaps.jsonl`, `feedback.jsonl` and the "resolved" marks, and from the memory of the running API (most-frequent-questions counter saved in `stats.json`, response cache), with no restart:

```sh
cd /opt/chatbot
venv/bin/python -m scripts.forget --user name@example.org --last 1     # their last question
venv/bin/python -m scripts.forget --user name@example.org --all        # everything, feedback included
venv/bin/python -m scripts.forget --rid a1b2c3d4e5f6                    # one question, by id
```

It first lists the questions it found and asks for confirmation (`--dry-run` stops there, `--yes` skips the question). It calls `POST /usage/forget` on `http://127.0.0.1:8000` (`--api` to change it) and needs `ADMIN_API_KEY` from `.env`, so it must run as the owner of `.env` or as root. The id of an anonymous visitor's question can be read in `/var/log/chatbot.log` next to the time it was asked.

Not covered: notification emails already sent for a report, and copies kept by the model provider for questions that reached it (see [Privacy and Security](privacy-and-security.md)).

### Automated Evaluation Script

`scripts/eval.py` runs 9 test questions and measures retrieval and answer quality:

```sh
# Retrieval only (faster)
venv/bin/python -m scripts.eval --no-llm

# Retrieval + full LLM answer
venv/bin/python -m scripts.eval
```

**Metrics measured:**

| Metric               | Description                                              |
|----------------------|----------------------------------------------------------|
| Retrieval OK         | Questions for which sufficient chunks are found          |
| Keyword score        | % of expected keywords present in the answer (full mode only) |
| Average time         | Milliseconds per question (retrieval only with `--no-llm`, full answer otherwise) |

Results are saved in `data/eval_results.json`. In full mode each question goes through the normal answer path: with `claude`, `bedrock` or `openai` it is a paid API call, and questions with no or weakly relevant retrieved content are logged in `gaps.jsonl`.

**Included test questions (replaceable with site-specific ones):** identity card, change of residence, school transport, access to records, library hours, waste tax, building permit, municipal police, nursery school.

---

## Troubleshooting

### Backend not responding

```sh
service chatbot status
tail -f /var/log/chatbot.log
curl http://127.0.0.1:8000/health
ls /var/run/chatbot.maintenance   # if present, the watchdog will not restart the service
```

### Empty vector store (chunks=0 in all responses)

```sh
# Check how many chunks are indexed
curl -H "X-Admin-Key: <key>" http://127.0.0.1:8000/health   # → indexed_chunks
venv/bin/python -m indexer.indexer --stats                    # chunks on disk

# If 0: run a full sync
venv/bin/python -m scripts.sync full
```

### Ollama unreachable

```sh
ollama list                      # check available models
curl http://localhost:11434/api/tags
# If Ollama is not responding:
service ollama start             # or equivalent command on FreeBSD
```

### Upgrading Ollama

The `ollama` package is locked (`pkg lock ollama`), so a general `pkg upgrade` cannot change it: a new Ollama version can compute slightly different vectors, and vectors that no longer match the index degrade search until everything is re-embedded. Upgrade it on its own:

```sh
cd /opt/chatbot
venv/bin/python -m scripts.embed_check save /root/embed_before.npz      # with the current version
pkg unlock -y ollama && pkg upgrade -y ollama
service ollama stop; while pgrep -q -f /usr/local/bin/ollama; do sleep 1; done; service ollama start
venv/bin/python -m scripts.embed_check compare /root/embed_before.npz   # exits 2 if the vectors changed
pkg lock -y ollama
```

The Ollama log (`/var/log/ollama-<user>.log`) grows with every request. newsyslog cannot rotate it, because the rc.d script starts `daemon(8)` without `-H` and the file would not be reopened; `scripts/rotate_ollama_log.sh` copies and truncates it instead (it appends, so this is safe). Run it daily from `/etc/crontab` as root: `0 4 * * * root /opt/chatbot/scripts/rotate_ollama_log.sh` (rotates above 50 MB, keeps 8 compressed copies; `OLLAMA_LOG_MAX_KB` and `OLLAMA_LOG_COUNT` change that).

Do not use `service ollama restart`: if the old process has not exited yet, `start` finds it, gives up ("process already running") and leaves Ollama down, and with it every answer. Keep a copy of the old package (`/var/cache/pkg/ollama-<version>.pkg`) to go back with `pkg unlock -y ollama && pkg delete -fy ollama && pkg add <file>`. Since 0.31 the rc.d script defaults to `ollama_user=nobody` with models in `/var/lib/ollama/models`. Do not run Ollama as root: a flaw in its model download (CVE-2026-103663, versions 0.34.2 to 0.35.0) allows writing a library that is loaded after a restart, which as root means a full takeover. Create a dedicated account (`pw useradd ollama -d /var/db/ollama -s /usr/sbin/nologin`), copy the models to `/var/db/ollama/.ollama/models`, `chown -R ollama:ollama /var/db/ollama`, set `ollama_user="ollama"` in `/etc/rc.conf`, then stop, wait for the old process to exit and start (never `restart`), and run `embed_check compare` as above.

### Updating the Python packages

The server installs the packages pinned, with their hashes, in `requirements-lock.txt` (Dependabot proposes the updates as pull requests). After merging, on the server, as root:

```sh
cd /opt/chatbot
venv/bin/pip install --dry-run --require-hashes -r requirements-lock.txt --report /tmp/pipreport.json   # which packages change, wheel or source
cp -Rp venv deploy_backups/$(date +%Y%m%d)_venv                     # to go back: stop, put the copy back, start
umask 022
lockf -t 3600 /var/db/zautte-sync/sync.lock venv/bin/pip install --require-hashes -r requirements-lock.txt
su -m zautte -c "venv/bin/python -I -c 'import httpx, pypdf; httpx.Timeout; pypdf.PdfReader'"   # as the service account, before the restart
service chatbot restart
```

- **umask 022**: the virtual environment belongs to root and is read by the service account and by the sync account. Installed with a stricter umask (077), the new packages are readable only by root: for the service account a package becomes an empty folder, and the API stops at start with errors such as `module 'httpx' has no attribute 'Timeout'`. The import as the service account catches it before the restart, as long as it also touches a name inside each package (`httpx.Timeout`): an unreadable package still imports, empty; to repair, `chmod -R go+rX venv/lib/python3.11/site-packages` or put the copy back.
- **Sync lock**: the cron wrappers of the sync jobs (`news_sync.sh` included) take the same lock and skip their run while it is held, so none of them starts with half the packages installed.
- Packages that come as source (`.tar.gz` in the report) are compiled on the server: check before installing that it has what they need to build.

### Vector store integrity

`data/vectorstore/` holds `embeddings.npy`, `metadata.json`, `ids.json` and `manifest.json`. A save writes the three files aside first, renames them one after the other and writes the manifest last; at load the files must match it. If they do not (a save was interrupted), or any file cannot be read, the log says `Vector store unreadable`, the API works with an empty store and **nothing overwrites the files on disk**: sync jobs fail at their first write instead of replacing the real index with an empty one. Restore the latest backup (see Backup above) and restart. A store written before the manifest existed loads without it, and gets one at its next save; `python -c "from indexer import vector_store as vs; vs.write_manifest()"` (as the sync account) creates it at once. Rows that are not numbers, or whose length is not 1, are neutralised at load and logged.

### Changing embedding model

Vectors from different models (or from a different Ollama version, which can also change them) are not comparable: if `OLLAMA_EMBED_MODEL` changes, every chunk must be re-embedded. `scripts/reembed.py` does it without crawling again: the API keeps answering with the old model while the new vectors are computed, and the switch needs only an API restart (about 15 seconds). Example with `bge-m3`, the current default:

```sh
ollama pull bge-m3
# 1. compute the new vectors in a cache, while production keeps using the old model
#    (resumable; identical texts are embedded once; --threads N limits the Ollama threads
#    to leave CPU to the API)
nice venv/bin/python -m scripts.reembed build --model bge-m3 --cache /opt/chatbot/data/reembed/bge-m3
venv/bin/python -m scripts.reembed status --cache /opt/chatbot/data/reembed/bge-m3
# 2. with no sync running (LOCK as in the manual sync above): rewrite embeddings.npy (chunks added after the build are
#    embedded now), then switch the model in .env and restart the API
lockf -t 0 $LOCK venv/bin/python -m scripts.reembed apply \
    --model bge-m3 --cache /opt/chatbot/data/reembed/bge-m3 --backup /opt/chatbot/data/backups_keep
sed -i '' 's/^OLLAMA_EMBED_MODEL=.*/OLLAMA_EMBED_MODEL=bge-m3/' .env
service chatbot restart
```

The similarity thresholds and fusion weights in `api/rag.py` (`MIN_SIMILARITY`, `RETRIEVAL_CONFIDENCE`, `VECTOR_WEIGHT`/`BM25_WEIGHT`) depend on the model and must be calibrated again. A model with a different vector size also needs `EMBEDDING_DIMENSION` changed in `config/settings.py` before `apply`. The old vectors saved by `apply --backup` allow going back only until the next sync adds or removes chunks; after that, going back means re-embedding with the old model. On a new installation, simply clear the store and run `scripts.sync full`.

### Changing chunking configuration

Chunking is set by `CHUNK_SIZE` (800) and `CHUNK_OVERLAP` (100) in `config/settings.py` and by `MAX_PARAGRAPH_CHARS` (1200) in `indexer/chunker.py`. To re-chunk the corpus already downloaded:

```sh
LOCK=/var/db/zautte-sync/sync.lock; [ -d /var/db/zautte-sync ] || LOCK=/var/run/chatbot-sync.lock
lockf -t 0 $LOCK venv/bin/python -m scripts.sync full-index
```

It does not crawl: it uses `data/crawl_cache/index.json`. It clears the store first, so chunks from `MIGRATED_DOMAINS` and inbox documents already in `data/inbox/processed/` are lost (move them back to `data/inbox/` to re-index them). Every chunk is re-embedded, which takes hours.

### Manual restart

```sh
# Restarts only the API; a running `python -m scripts.sync` is not affected
service chatbot restart
# Alternative: kill the API process with SIGKILL (it ignores SIGTERM, see
# "Shutdown"); start.sh and daemon exit, and the watchdog restarts the service
# within a minute
pkill -9 -f "api.main:app"
```

### Cron email with "Permission denied"

```sh
chmod +x /opt/chatbot/scripts/watchdog.sh
chmod +x /opt/chatbot/scripts/backup_vectorstore.sh
chmod +x /opt/chatbot/scripts/incremental_sync.sh
chmod +x /opt/chatbot/scripts/full_sync.sh
chmod +x /opt/chatbot/scripts/news_sync.sh
chmod +x /opt/chatbot/scripts/rotate_ollama_log.sh
chmod +x /opt/chatbot/scripts/setup_sync_user.sh
```

---

← [Frontend Widget](widget.md) · [Documentation index](README.md) · [Privacy and Security](privacy-and-security.md) →
