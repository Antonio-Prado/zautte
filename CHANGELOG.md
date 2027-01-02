# Changelog

All notable changes to Zautte are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/) (`0.x` while it is a pilot: minor versions for new
features, patch versions for fixes). The version lives in `version.json`; CI fails when it does
not match the latest entry below. Changes that only touch an installation's own files (known
facts, texts, logos, see [Configuration](docs/configuration.md)) are not released.

## [Unreleased]

### Security
- `requirements-lock.txt`: orjson is no longer installed. Its latest version, 3.13.0, has four known
  vulnerabilities and no fixed release (CVE-2026-111182, CVE-2026-111186, CVE-2026-111189, CVE-2026-120506).
  It came with langsmith, a dependency of langchain-core: langsmith 0.16.12 (was 0.14.17) uses meteorjson, the
  fork of orjson maintained by Trail of Bits until 31 May 2027. langchain-core 1.9.6 (was 1.7.3) and
  langchain-protocol 0.0.22 (was 0.0.21). Zautte calls neither JSON library directly. meteorjson 3.13.0 has three
  advisories of its own, of medium severity, not fixed in a release yet.

### Changed
- `scripts/setup_freebsd.sh` stops with a message when Rust is older than 1.95, which meteorjson needs to be
  built: the older orjson it used to fall back to is no longer a dependency.

## [0.68.1] - 2026-12-28

### Fixed
- Tables of figures and forms are no longer taken for PDFs without text (`legible()` in
  `indexer/pdf_extractor.py`). The check wanted letters to be a third of the characters and odd characters no
  more than a fifth: a table of amounts or a list of file numbers has fewer letters, and a form has more dots to
  write on than words. Their text was replaced by the OCR of the page, less exact, and the weekly report asked the
  offices to publish again files that were already searchable. Now the dots, lines and dashes to write on are left
  out before counting, and a text with few letters is legible when it has at least ten words, five of them
  different, and half of what stands between two spaces is a word or a number as people write them («1.250,00»,
  «31/12/2026»), not what a font without a Unicode map gives («/0/1/2», «8,-1»). What was legible stays so.
  Measured on 1,532 entries of a list of PDFs without text made by an installation: 79 are now read as they are
  (forms, tables and lists), and none of the texts made of control codes or glyph numbers is accepted.

### Documentation
- The OpenAI-compatible provider (`LLM_PROVIDER=openai`) is named next to Claude and Ollama in the README, the
  architecture, the pipeline of an answer, the installation, the security policy and the bug report template; the
  section on hosted models in a public administration is no longer about Claude only.
- [Operations](docs/operations.md): how to change the model provider (check, limits, going back, texts that name
  it) and how to update the Python packages on the server (dry run, copy of the environment, `umask 022`, import
  as the service account before the restart).
- `publiccode.yml`: Ollama is no longer listed as optional; it computes the embeddings with every provider.

## [0.68.0] - 2026-12-18

### Added
- A question the search finds nothing for is searched once more with its misspelled words corrected
  (`api/typos.py`, `_retrieve_spelled()` in `api/rag.py`, `index_knows()` in
  `indexer/vector_store.py`). «come si chiama il sgreario generale» got the fixed «Non ho trovato
  informazioni»: no page has «sgreario», and without it the page of the Secretary General came first
  at 0.489, under the 0.50 threshold (written right, 0.554). A word is corrected only when no passage
  of the index has it, to the one word of the known facts' keywords and the synonyms nearest to it
  (letters to add, remove, change or swap: at most 1 for words under eight letters, 2 from eight; same
  first letter; words of fewer than five letters, names with a capital letter and ties are left as
  they are). A question that found something is never changed, and the model reads the question as
  it was written. On the 510 questions of the pilot, the only one that found nothing and changes is
  that one.

## [0.67.0] - 2026-12-14

### Added
- In a conversation, the pages the previous answers linked (at most two, the latest answer first) are
  given to the model again after the usual places, their beginning and the parts closest to the
  question within 3,000 characters, with a note that says they were linked in an earlier answer
  (`CITED_DOCUMENTS`, `CITED_DOCUMENT_CHARS`, `cited_links()` in `api/rag.py`; `retrieve_context`
  takes them as `cited`). Asked «prima mi hai detto ottobre… cambi idea o menti?», the model no longer
  had the news item of the meeting of 16 October 2026 it had cited two answers before, since the
  search for the new question did not find it, and it took that date back as «not on the site». Pages
  already among the passages and links that are not documents of the index are left out.

## [0.66.0] - 2026-12-14

### Added
- Questions that ask for the most recent thing («c'è un incontro più recente?», «qual è l'ultima
  allerta?», «novità sui lavori del lungomare?», «a che punto è…?») get the newest news items of their
  topic, at most two, after the usual places (`LATEST_NEWS_PASSAGES` in `api/rag.py`,
  `latest_news()` in `indexer/vector_store.py`). The search finds the items that look like the
  question, and on a subject with twenty of them over two years those are the older ones: asked for a
  DMO meeting more recent than the one of 16 October 2026, the answer gave one of November 2025. The
  topic is the news item closest to the question; the items of the same topic are those close to it
  (cosine 0.62), not merely close to the question, so a newer item on another subject («Il Consiglio
  comunale torna a riunirsi») is left out. Items older than that closest one are not added, items
  already among the passages count without being repeated, and the same item on the main site counts
  once.

## [0.65.0] - 2026-12-11

### Added
- `offices.aliases` in `crawl_extra.json`: the words people use for an office that its page does not
  carry, by the address or path of the page of the unit (`"/it/unita_organizzative/…": ["personale",
  "risorse umane"]`). «Chi è il responsabile del personale?» got no name: the fact of the office
  heads is added to a question only when it has a word of the role and a word of the offices, and the
  office in charge of the staff is called «Organizzazione e capitale umano» on the site, its page never
  says «personale». The same held for «ragioneria», «protocollo», «URP», «biblioteca», «stipendi»,
  «concorsi», «manutenzione». `scripts/office_heads.py` now adds the words of the aliases to the
  gate of the fact (a one-word alias as it is, short ones such as «urp» too; in a phrase each word of four letters or more) and writes them next to their
  unit («Ufficio di riferimento per: …»), with a line telling the model that a question on one of them
  is about that office. A key that is not a listed unit is logged and left out. Unlike a keyword of
  `config/offices.json`, an alias does not make the office suggested for every question with that
  word. A `require_any` of the configuration is still the whole gate.

## [0.64.3] - 2026-12-07

### Fixed
- A file over the size limit or a redirect to an address outside the allowed domains (a SPID login)
  counted as a failure of the site: on 7/12/2026 five archives over 100 MB in a row, served normally,
  made the crawl stop asking the site of the attachments, and 1,134 of them were not read again that
  week. These refusals of the crawler (`OUR_REFUSALS`, the new `netpolicy.NotAllowed`) no longer count
  towards `CRAWL_HOST_MAX_FAILURES`, nor among the failed requests that make the crawl keep the pages
  it did not reach. A network error, a 429 or a 5xx still count.
- `pdf_exclude_patterns` only kept a PDF out of a page's attachments: a link to it was still followed
  like any other link and the file indexed as a direct PDF (the office-hours prospectus excluded on
  4/12/2026 was indexed on 7/12/2026). An excluded PDF is now neither followed as a link nor saved when
  an address without `.pdf` serves it (`crawler.pdf_excluded()`). `scripts/cleanup_index.py`, which
  applies the crawler's `should_skip()`, removes the ones already in the crawl index.

## [0.64.2] - 2026-12-04

### Fixed
- `scripts/page_attachments.py`, run by hand to fill the page → PDFs map without a crawl, slept
  `CRAWL_DELAY_SECONDS` between two pages: about two hundred requests a minute to one site, several
  times what the crawler allows itself since 0.62.6. It now reads at the pace of the crawler
  (`CRAWL_HOST_INTERVAL` seconds between two requests to the same site), does not ask again for a
  page the site refuses (429, 5xx) and waits what the site says before the next one; after
  `CRAWL_HOST_MAX_FAILURES` refusals in a row that site is left alone for the rest of the run. New
  option `--match TEXT`: only the pages whose address contains the text.

## [0.64.1] - 2026-12-03

### Fixed
- In the log of the messages of the restricted area the sentence of a fixed reply began with a
  blank space.

## [0.64.0] - 2026-12-03

### Added
- The log of the messages of the restricted area shows the fixed replies too. A question can
  end without an answer of the model: it contained personal data and was refused, the service
  was under maintenance, the user had reached the daily limit, another answer was still being
  written, or an error stopped it. The user read a fixed sentence and the log showed nothing,
  or an «answer interrupted» with no text. These replies are now recorded in
  `data/notices.jsonl` (time, user, question id, kind) and `GET /usage/messages` returns them
  with the other messages, each with the sentence the user was shown (`notice`, `notice_text`,
  `notice_by_widget`). Logged-in users only, like the other logs.
- The text of a question refused for personal data is still never recorded, not even masked:
  its line says only that the user was shown the refusal at that time. The other notices keep
  the question, masked like every question.
- The file expires with the answers (`RETENTION_USAGE_TEXT_DAYS`), is removed by the deletion
  on request, and is separate from `usage.jsonl`, so a refusal does not count against the daily
  limit when the counters are rebuilt after a restart. A client that retries a refused request
  does not fill it: the same question refused again for the same reason adds no line for 30
  seconds, and no user adds more than 100 lines a day.

## [0.63.1] - 2026-12-03

### Fixed
- In a follow-up question the model no longer finds a placeholder where it had given a phone
  number or an email address. The conversation memory kept the answers masked like the
  questions (since 0.7.33), so a number that was not in `PII_KEEP_PHONE_PREFIXES` came back to
  the model as `[telefono]`: asked about «the mobile number you gave me», it did not know which
  one it was, and if it wrote the number again from memory the check on phone numbers could
  replace it with «(numero non presente nelle fonti)». The memory now keeps each answer as it
  was sent to the user; the questions stay masked. What goes back to the model provider, and
  to the provider of the second model when `SHADOW_OPENAI` is on, is the text the answer was
  made of: a personal datum the answer quoted from a source, or one of the user that the
  question filters did not recognise and the model repeated, is no longer masked there. The
  memory lives two hours at most and is never written to disk, as before.

## [0.63.0] - 2026-12-03

### Changed
- The log of the answers (`data/answers.jsonl`, the «messages» of the restricted area) records
  each answer as it was sent to the user, with no masking. Since 0.7.33 the answer went through
  the masking of the questions before it was recorded, so a phone number or an email address the
  answer took from the sources was shown as `[telefono]` or `[email]` unless it was listed in
  `PII_KEEP_PHONE_PREFIXES` or `PII_KEEP_EMAIL_DOMAINS`, and whoever checked the answers could
  not read the number the user had been given. A personal datum an answer quotes from a source
  (a tax code in a published act, for example), or one of the user that the question filters did
  not recognise and the model repeated, is now kept in clear until the answers expire
  (`RETENTION_USAGE_TEXT_DAYS`). Answers recorded before this version stay as they were
  recorded. Nothing else changes: the conversation memory sent back to the model provider, the
  log of the second model (`shadow.jsonl`) and the answer excerpt kept with a feedback are
  masked as before.

## [0.62.11] - 2026-12-03

### Fixed
- A page that answers «not found» once is no longer reported as gone. The job that reads again the
  pages the facts come from recorded a page as gone at the first 404 or 410, and a site answered
  404 for a page that was there a minute later: the mail of the morning after would have told the
  keeper of the facts that the source of a fact had been taken off the site. A page is now
  reported as gone when two readings in a row do not find it (`gone_runs` in its record counts
  them; a reading that finds the page, or that fails for another reason, starts the count again),
  so a page really taken off the site is reported one day later.

## [0.62.10] - 2026-12-03

### Fixed
- A site that answers one time in two is no longer reported as not readable every few days. The job
  that reads again the pages the facts come from asked each page once: a request that timed out
  counted as a failed reading, and three in a row put the page in the mail, also when the page was
  there and the same request answered in half a second a moment later. A request that fails on
  the network (a timeout, a connection that is not made) is now tried once more after half a
  minute, at most five times a site in a run, so that a site that is really down does not hold the
  job. The answers 429 and 503 are waited for as before, and what is not the network (the address
  outside the crawl's policy, a page too large) is not tried again.

## [0.62.9] - 2026-12-03

### Fixed
- A piece of news no longer reports every known fact taken from the news site. The job that reads
  again the pages the facts come from (`scripts/known_facts_watch.py`) compares the main text of a
  page, and on a site that shows the latest news in a column next to the article that column is
  part of it: each new piece of news opened an alert, with the same six lines, for all the facts
  whose source is an article of that site (five in one mail). A site can now say where the text of
  its pages is, with a CSS selector for each host in the `facts_watch` key of
  `config/crawl_extra.json`: `"content": {"news.example.org": "h1.entry-title, .entry-content"}`.
  Only the text of those elements is compared; when the selector finds nothing (the site was
  redone) the whole main text is compared, as before. A text cut in another way cannot be compared
  with the one kept from the day before, so when the selector of a site is added or changed the
  next reading of its pages reports nothing and becomes what later readings are compared with,
  closing the alert that was open on them (`recut` in the history of the page).

## [0.62.8] - 2026-12-01

### Fixed
- A mistake of a previous answer is said openly. Asked why it had not used the latest documents, the
  assistant answered that it had «answered on both years», which was not true; told that it had named the
  wrong signatory, it called the user's premise, made of its own words, «not confirmed». The rules against
  retracting a right answer when the user only asks for confirmation forbade writing that a correction was
  being made. Both prompts now ask, when the context contradicts something said in an earlier answer, to say
  so in one sentence at the start, naming the wrong detail and the right one; a confirmation question still
  gets what the context supports.
- With two yearly versions of a document in the context, the latest is used and each detail is given to its
  year: the signatory of the 2025 notice had been given to the one of 2026.
- People's personal data are not given even when a document contains them: asked who an officer was, the
  answer gave his date and place of birth from his CV. Name, role, post, published qualifications and
  experience and the contacts of the office stay.

## [0.62.7] - 2026-12-01

### Fixed
- A document republished for a new year with its title reworded is a version of the old one. The notice
  of the 2026 salary progressions («Avviso … riservata ai dipendenti a tempo indeterminato … anno 2026»)
  reworded the title of 2025 («… di classificazione del personale, riservata ai dipendenti di ruolo …
  anno 2025»), so the two were not a series: the older one was not lowered and the newer one was not
  brought in when the search found only the older. Two titles of a section are now versions of one
  document when both name the year as an edition («anno 2026», «2024/2026»), have no date and no act
  number, are not acts, are of different years and share at least 60% of their words; not in a chain.
  On the production index this joins the notices and the yearly management plans (PEG), and no act.

## [0.62.6] - 2026-12-01

### Fixed
- A site that refuses requests no longer makes the syncs remove its pages. On 30/11/2026 and 1/12/2026
  the Comune's site answered «429 Too Many Requests» (and, briefly, «Servizio in manutenzione») to most
  requests: the pause between requests was skipped after every error, so after the first 429 the crawler
  sent one request every 125 ms (233 in a minute, all refused); the pages behind the refused ones were
  never reached, and the incremental and full syncs removed 7,371 and 46,841 passages of pages still on
  line (service cards, offices, forms). Now every request to a host waits at least `CRAWL_HOST_INTERVAL`
  seconds after the previous one, a 429 slows that host down, a 429 or a 5xx is tried again after the
  `Retry-After` the site gives, a host that keeps failing is not asked again in that crawl, a known URL
  is removed only when the site answers 404 or 410 or when (almost) no request of the crawl failed, a
  full crawl keeps from the previous index the pages it could not read, and a sync that would remove
  more than 5% of the crawled passages skips the cleanup, logs an error and sends an email.

## [0.62.5] - 2026-12-01

### Fixed
- The abbreviations with which a document says who approved an act are given as written. A passage of the
  town plan says the green areas are managed «secondo il Regolamento del verde (delibera C.S. 157 del 10
  maggio 2006)», and the answer wrote «delibera del Consiglio Comunale n. 157»: the model expanded «C.S.»
  from memory into something the document does not say. Both prompts now ask to keep «C.S.», «D.G.C.»,
  «C.C.» and the like as written and to explain them only with a meaning the context gives.

## [0.62.4] - 2026-12-01

### Fixed
- An act the answer names by number and date is listed under it. «Esiste un piano del verde pubblico e
  privato?» was answered with two resolutions, «Delibera n. 147 del 12/10/2026» and «Delibera n. 114 del
  24/10/2026», and no source at all: a source counted as cited only when the answer carried its link or
  its title, and an act is named the way the label of its passage gives it to the model («atto=Delibera
  n. 147 del 12/10/2026»), not by its long title. A source that is an act now counts as cited when the
  answer names its number and date, with the date in figures or with the month in words.

## [0.62.3] - 2026-11-30

### Fixed
- An acronym in the question works like the words it stands for. «Quanto tempo prima della scadenza posso
  procedere al rinnovo della CI» got «not found»: the known fact on the identity card says when it can be
  renewed, but «CI» is none of its words, and the search, with «CI» alone, brought only pages about CIIP and
  budgets. A `config/synonyms.json` key with a capital letter (`"CI"`, `"C.I."`) is now an acronym: it
  matches only written that way and as a whole word, so «ci» the pronoun («ci sono», «cosa ci serve») and
  «CIIP» are left alone, and its words are added to the search and count for the known facts.

## [0.62.2] - 2026-11-30

### Fixed
- The date given with the question also names tomorrow and the day after tomorrow, with their weekdays
  («Data di oggi: lunedì 30/11/2026; domani: martedì 01/12/2026; dopodomani: mercoledì 02/12/2026»), so
  the model does not count days across the end of a month. On 30 November it twice wrote that the TARI
  balance due on 2 December was due «domani», as if November had 31 days.

## [0.62.1] - 2026-11-30

### Fixed
- An application to the pilot sent again by the same email is not recorded twice. A citizen sent the
  same form at 11:12 and at 11:16; the second was accepted and the first stayed among the applications
  to decide, where «Accept» could only fail because the email already had an account.
  Now `POST /apply` records nothing, and sends no second e-mail to `APPLY_NOTIFY_EMAIL`, while an
  application of the same email waits for a decision or the email has an account; the answer is the
  same `{"ok": true}`, so the form does not tell who applied. After a rejection, or once the account
  is removed, the person can apply again.

## [0.62.0] - 2026-11-30

### Added
- A name the question writes with capitals («Giorgio Vanni», «Max Gazzè») is looked up word for word in
  the index: the passages that contain it (at most `NAME_PASSAGES`, 3, one per document) are added after
  the `RETRIEVAL_TOP_K` places whatever their semantic score, when at most `NAME_MAX_DOCUMENTS` (30)
  documents contain it. Asked «Hai qualche informazione su Giorgio Vanni nella tua knowledge? Ho 80 anni…»,
  the search found nothing at all: the three passages of the Christmas programme that name the singer
  scored 0.19-0.37, under `MIN_SIMILARITY` (0.50), and Zautte gave the fixed «no information» answer.

## [0.61.3] - 2026-11-30

### Fixed
- On the day of a council session, the session is the next one, not the last one held: the convocations
  page gives no time, and the calendar fact counted a session dated today as held from midnight, then
  said that no later session was convened. Asked «quando c'è il prossimo consiglio comunale?» at 00:44
  on the day of the open session of 30 November (18:00), the model answered that the convocation of the
  next session was not yet published. A session dated today now has its own line («Seduta di oggi»).

## [0.61.2] - 2026-11-29

### Fixed
- The text of an act asked for by number comes first, before the known facts, as a linked document does;
  the passages the search found in an act named by number (at most `ACT_SEARCH_PASSAGES`, 2) come after
  the `RETRIEVAL_TOP_K` places instead of competing for them. The known facts that the words of the
  question bring took all seven places: «dammi il testo completo della delibera di Consiglio n. 121» got
  six of them (the acts portal, the council, its sessions, the latest acts, and the school books fact
  for the word «testo»), and the act was cut off; the model answered that its text was not available.

## [0.61.1] - 2026-11-29

### Fixed
- Of an act named by number, the search keeps the passages the act does not already give. All the search
  results of the same document were dropped in favour of its first passage (or, since 0.61.0, its
  beginning): asked «sei certo che la delibera n. 121 parli di scioperi?», the passage of the minutes with
  the mobilisation, found by the search, never reached the model, which said it could not confirm it.

## [0.61.0] - 2026-11-29

### Added
- The text of an act asked for by number («dammi il testo completo della delibera n. 121 del 2026», «di
  cosa parla la determina n. 1200 del 2025?») is given from its beginning, in its order, within
  `LINKED_DOCUMENT_CHARS`, in place of its first passage (`_with_act_texts()` in `api/rag.py`). That
  passage names the act and lists its attachments: with it alone, asked for the text of a resolution that
  approves the minutes of a council session (357 passages), the model answered that it had only the
  certificate of publication. A cut text carries a note that says so and that the whole text is on the
  page of the act; of a cut act, the passage closest to the question is added when the beginning does
  not have it, as for a first passage chosen by the search.

### Changed
- The prompt rule on answers the user calls wrong now also covers «sei certo?», «ne sei sicuro?»: a
  question asking for confirmation does not say there is a mistake, so the answer confirms with the source
  what the context supports and corrects only what it contradicts, without «devo correggere» or apologies.
  Asked «sei proprio certo che si parli di scioperi?», the model retracted a mostly right answer and
  apologised for it. A new rule: of a long document the context often gives some parts only, and what
  they do not mention is not therefore absent from the document.

## [0.60.0] - 2026-11-28

### Added
- For a page that changed, the report of the known facts can ask the model what to change in the fact
  (`scripts/known_facts_draft.py`, `KNOWN_FACTS_DRAFT_MAX` proposals a mail, default 0 = none). The mail
  already gives the lines added to the page and taken out of it; comparing them with a fact of some
  thousand characters was left to the reader. The model that answers the questions (`LLM_PROVIDER`:
  Claude, Claude on Bedrock or an OpenAI-compatible API) receives the fact, what changed and the page as
  it is now, and answers whether the fact still holds and, if not, which sentences to replace. The
  proposal is printed in the mail under the page and is never applied: the page is text from the web,
  which the prompt tells the model to treat as data, and the answer goes into the mail as a few plain
  lines. Asked only for the items that are new that day, not for the weekly reminders; a model that
  cannot be reached leaves the mail without the proposal. `--drafts N` asks for them also in a dry run.

### Fixed
- The mail of the known facts said the source pages are read again «every morning»: they are read once
  a day, at the hour of the cron line.

## [0.59.0] - 2026-11-28

### Added
- The pages the known facts come from are read again every day (`scripts/known_facts_watch.py`, from
  cron). A curated fact names the page it was written from as its `source`; when that
  page changed or was taken off the site, the fact went on saying what the page said the day it was
  written. The first check found four sources of 106 gone from the site. The job keeps the main text of
  each page (without menus, header, footer, forms and the lines listed in `facts_watch.ignore_lines`, such
  as a counter of visits; a PDF is compared byte by byte) in `KNOWN_FACTS_WATCH_FILE` and records the
  pages that are gone, the ones whose text is no longer what it was when their facts were last edited
  (one open alert per page, with the lines added and taken out since then), the ones that could not be
  read for three runs, and, when a fact asks for it with `"watch": {"appears": "…"}` or
  `"disappears"`, the day a page gets or loses what the fact is about («not published yet»). A fact
  whose source changes every day says `"watch": false`. The first reading of a page reports nothing.
- `scripts/known_facts_report.py` also lists what the watch found, each item until the fact that comes
  from that page is edited (moving its `review_by` is enough), the watch job itself when it has not read
  the pages for two days, and the dynamic facts that no job has written for `KNOWN_FACTS_STALE_DAYS`
  days (3): a job that can no longer read its page keeps its last
  fact, which went on being answered with nobody told. What a page says goes into the mail as short
  plain lines. An existing installation adds the cron line of `docs/operations.md` by hand.

## [0.58.1] - 2026-11-28

### Fixed
- The fact with the votes of the council's latest session (`scripts/council_votes.py`) tells the model
  more firmly to report the figures and stop there. Asked «is the majority solid?», the assistant
  declined to judge and then went on to sum the votes up («a mixed picture», «some defections in the
  majority») with the party of some councillors next to their names. The instructions of the fact now
  rule out any comment on the figures, saying who belongs to the majority or to the opposition, and
  parties next to the names unless the question asks for the group of a councillor.

## [0.58.0] - 2026-11-28

### Added
- `scripts/council_votes.py`, daily from cron: how the council voted in its latest session, as a dynamic
  known fact (`council-votes`). Once the resolutions are indexed in full, each one says who was present
  and how many voted for, against or abstained, often with the names; but a question about «the last
  votes in the council» names no resolution, the search did not bring those passages up, and the
  assistant answered that it had no access to the results. The job downloads nothing: it reads the
  metadata of the index, keeps the passages of the configured sources where a vote is recorded (a
  record broken off by the end of a passage goes on in the next one; the note of who came into the room
  during a debate is not a vote), and writes the resolutions of the latest session that has any, each
  with its number, date, subject, page and the lines of the vote as they are written. Configuration:
  the `council_votes` key of `config/crawl_extra.json` (`source_contains`, `page_url`, the patterns,
  `sessions`, `keywords`, `require_any`); without it the job does nothing. An existing installation
  adds the cron line of `docs/operations.md` by hand.

## [0.57.0] - 2026-11-28

### Added
- A known fact may carry an end date and a date to check it again (`api/knownfacts.py`). A curated
  fact stays in `config/known_facts.json` until somebody takes it out, and nothing said when to look at
  it again: a fact saying «the Christmas programme has not been published yet» was still answered the
  day after the programme came out, and in the same conversation the assistant changed its mind at
  every question. `"expires": "YYYY-MM-DD"` is the last day the fact is used: from the day after the
  API leaves it out, without a restart (the date is read at every question; the answer cache is already
  dropped when the day changes). `"review_by": "YYYY-MM-DD"` only asks for a check: the fact stays in
  use. A date that is not a date never switches a fact off: it is logged and the fact is used as if it
  had none.
- `scripts/known_facts_report.py`, daily from cron: mails to `KNOWN_FACTS_REPORT_TO` (default
  `FEEDBACK_NOTIFY_EMAIL`) the facts that have expired, the ones that expire or are to be checked
  within `KNOWN_FACTS_REPORT_DAYS` days (7), the overdue checks and the mistyped dates. It keeps no
  state: a mail goes out on the days something happens to a fact, every day while a date is mistyped,
  and every Monday while a fact is expired or a check is overdue. An existing installation adds the
  cron line of `docs/operations.md` by hand.

## [0.56.7] - 2026-11-27

### Fixed
- The weekly incremental sync was skipped whenever it started together with the news sync. Both were
  due at 02:30 on Monday (the news sync runs every 15 minutes): the news sync took the lock first and
  `incremental_sync.sh` gave up at once (`lockf -t 0`), leaving only a line on syslog. Where it was
  found it had been skipped six Mondays in a row, and a document the site had republished at a new
  address was still answered from its old copy. The wrapper now waits for the lock (`SYNC_LOCK_WAIT`
  seconds, default 3 hours) before giving up, and the schedule in `docs/operations.md` starts it at
  02:37. An existing installation has to move its `/etc/crontab` line by hand.

## [0.56.6] - 2026-11-27

### Fixed
- A title longer than 200 characters keeps its beginning and its end (`chunker.short_title()`). It was
  cut at 200, and the subject of an act often ends with what tells it from the others: the orders on
  public quiet of every summer («… e di svago. Estate 2026.») had the same title in all their passages,
  and a question about summer 2026 got passages of 2024 and 2025. It holds for the documents indexed
  from now on.

## [0.56.5] - 2026-11-27

### Fixed
- The words of some PDFs were indexed joined together («successivaalleore01:00delgiornoseguente»,
  «OriginalediDeliberazionedelConsiglioComunale»). In the justified lines of the acts made with
  OnlyOffice and iText the gap between two words is not a space character, and pypdf joins them: of
  the resolutions read in full so far, 86% had at least one passage with such words. They are found
  neither by their letters nor by their meaning: asked until what time music is allowed, the answer
  had the right order and not the passage with the hours. When the text of pypdf has three or more
  words of 22 letters or more, the PDF is read again with pdfminer, whose text is kept if it is
  legible, about as long and has at most half of those words (`pdf_extractor._with_spaces()`). On the
  three acts tried: 55, 58 and 3 joined words with pypdf, none with pdfminer. It holds for the PDFs
  read from now on; those already indexed keep their text until they are read again.

## [0.56.4] - 2026-11-27

### Fixed
- «What does order n. 34 of 2026 say?» did not find the mayor's orders: the page of the transparency
  section lists them in blocks («Ordinanze 34/2026 31/07/2026»), not as cards with «Numero: …; Data: …»,
  and the index of the acts by number (`vector_store.find_acts()`) did not read that line. It does now,
  for the acts of the transparency section whose line opens with a kind of act. The number is the one of
  the register, as for the label of 0.56.2.

## [0.56.3] - 2026-11-27

### Changed
- The transparency job writes which act a passage is of in every passage after the first: a line
  «Ordinanza n. 34 del 31/07/2026» under the title, and the same label in the metadata (`act`), which the
  answer reads instead of the first passage (0.56.2). It holds for the acts indexed from now on; those
  already indexed are not read again (no change to the digest: tens of thousands of documents would be
  downloaded again) and get the label at answer time. The line is left out when two passages are compared
  to tell the same text published twice.

## [0.56.2] - 2026-11-27

### Fixed
- Two acts with the same subject were told as one. «What does the order on public quiet of summer 2026
  provide?» got the period of validity of the order of 3 July and the exceptions of the order of 31 July,
  as a single act: an act read in full gives its number and date in its first passage only, the others
  carry its subject, and the two orders have the same one. The label of each source that is an act of
  the transparency section now says which act it is («atto=Ordinanza n. 34 del 31/07/2026»): kind,
  number and date as the register gives them in the first passage of the same document
  (`vector_store.act_labels()`), for resolutions, determinations and orders. The prompt explains the
  label: two sources with the same title and a different act are different acts, not to be merged.
  Nothing is read or indexed again. The number is the one of the register: for a few acts it is not the
  one printed in the act (orders of 2022 listed under a general number, two orders listed among the
  resolutions under the number of their proposal).

## [0.56.1] - 2026-11-27

### Fixed
- The rows of the small tables read in full, whose row was not in the state of the job (left out by the
  rereads of early November), were taken for rows still to read: the first run of 0.56.0 would have
  downloaded and indexed again some hundreds of documents that have not changed. Seen in the dry run
  before any run. When the detail page of such a row gives the document already indexed, nothing is
  downloaded: the row is remembered and its page is not asked for again. Until 0.55.1 those detail pages
  were fetched again every night, without anything showing it.

## [0.56.0] - 2026-11-27

### Added
- The acts of a register can be read in full, not only listed (`scripts/amt_sync.py`). «Compare this
  year's waste tax rates with last year's» was answered «I do not have the rates»: they are only in the
  text of the two council resolutions, and of a search table with more than `max_table_details` rows the
  job indexed a short card per row (title, number, date, link). A bigger table named in `full_tables`
  (its `voceamt`) is now read in full all the same. The detail page of a row is read when the row is
  indexed, no longer while walking the table: a register of thousands of acts is read over several
  nights within `max_documents` and `max_minutes`, each row keeps its card until its turn comes, and a
  row already read is not asked for again. A detail page that cannot be read is tried again at the next
  run; one that holds no document keeps the row as it is.
- `skip_repeated_attachments` (general, or for a section): an attachment whose lines are, for the most
  part, already in the attachments read before it is left out. The acts of these portals carry the
  signed original, the opinions and a «complete» copy of them all: on a sample of 56 acts the copy was
  from a fifth to almost half of the text. Off by default; turning it on for a section reads its
  documents again once.

## [0.55.1] - 2026-11-26

### Fixed
- The fact with the heads of the offices (0.55.0) lists some forty pages of the same site, and before a
  passage reaches the model the links in its text are tried, to replace the dead ones: the first questions
  that brought the fact sent up to twenty requests at once to a site that refuses some tens of requests in
  a row, and again after every restart (the results are remembered in memory). A known fact can now be
  marked `links_checked` by the job that writes it, when every address in its text is a page the job has
  just read: `scripts/office_heads.py` does so, and the links of such a fact are not tried again. The
  links of every other passage and fact are tried as before.

## [0.55.0] - 2026-11-26

### Added
- Who heads each office (`scripts/office_heads.py`, daily from cron through `scripts/office_heads.sh`).
  «Marco Rossi è ancora il responsabile del Servizio Tributi?» was answered from the management plans of
  the past years («named as head in the plans up to 2025-2027, I cannot confirm he still is»), while the
  page of the office names somebody else: the plans carry the old name in hundreds of passages, and the
  page of the office did not come up in the search at all (58th for «chi è il responsabile del servizio
  tributi?», the first 21 are considered). The job reads the pages that list the offices
  (`offices.index_urls` in `crawl_extra.json`), then the page of each unit, and writes the dynamic known
  fact `office-heads`: every unit with the names under its «Responsabile» heading, or the statement that
  the page names none, the unit it belongs to, the date the page was last updated and its address. The
  answer gives the name the site gives today and does not say since when, nor what the person named in
  the question does now: the site does not say. The fact is injected when the question has a word of the
  role and a word of the units (a generic one, one of the name of a unit or of a head, or a keyword of
  `config/offices.json` for that unit); «responsabile del procedimento» and «responsabile della
  protezione dei dati» are other roles and do not bring it. The requests are five seconds apart and a
  429 is asked again after a wait: the site refuses some tens of requests in a row. The list is never
  written in part: when a page cannot be read the previous one is kept.

## [0.54.5] - 2026-11-26

### Fixed
- A question with the link of a document («posso partecipare a questo bando? https://…&dettaglio=176194»)
  was answered «the link does not correspond to any document», although the call had been indexed the
  night before with its PDF: an address cannot be searched, and its pieces only brought unrelated
  passages of the same portal. The links of the question that are addresses of documents of the index
  are now looked up (never fetched), taken out of the text used for the search, and each document is
  given to the model whole, as one passage before the others, when it is within 40,000 characters; of a
  longer one, its beginning and the passages closest to the question, with the omissions marked. Whole
  because the passage closest to «posso partecipare?» is not the one with the requirements (9th and
  later of 17 in that call). An answer on such a document costs more input tokens: up to about 13,000.

## [0.54.4] - 2026-11-26

### Removed
- News sync (`scripts/news_sync.py`): the joining of the short paragraphs of an article, added in 0.54.3
  (never tagged). Read again as one passage of 600 characters, the convocation of the open council
  session answered the detailed question («di cosa si parlerà? i cittadini possono intervenire?») in
  full, but a longer passage is found less easily by a short question: for «quando è previsto il
  prossimo consiglio comunale aperto?» it went from the 3rd place by meaning and the 5th by words to
  the 11th and the 162nd, out of the passages given to the model, and the answer lost the hour of the
  session. Articles are again indexed one passage per paragraph.

## [0.54.3] - 2026-11-26

### Fixed
- News sync (`scripts/news_sync.py`): an article of the Bulletin written in short paragraphs was indexed
  as one passage per paragraph, and the paragraphs under 80 characters were lost. The convocation of an
  open council session had the hour in one passage, the subject in another that the search never
  reached, and «Chiunque potrà partecipare ed intervenire.» nowhere. A paragraph is now joined to the
  one before when either is shorter than 250 characters or the one before ends with a colon, up to 1000
  characters per block. It applies to the articles read from now on; an article already indexed is
  read again when it changes.

## [0.54.2] - 2026-11-26

### Fixed
- Query expansion (`expand_query`, `config/synonyms.json`): a key with two meanings added its words to
  every question. «aperto» adds the words of the opening hours («orari», «sportello», «ricevimento»), so
  «quando è previsto il prossimo consiglio comunale aperto?» was searched as a question about office hours
  and the news that convened the open session fell from the 3rd place to the 59th, out of the passages
  given to the model. An entry of `synonyms.json` can now be an object
  `{"add": [...], "unless": [...]}`: the words are not added when one of the `unless` words starts a word
  of the question. The list form keeps working.

## [0.54.1] - 2026-11-26

### Fixed
- Council sessions calendar (`scripts/council_sessions.py`): a session listed as «O.d.G. Consiglio
  Comunale aperto del 30/11/2026» was not marked as an open session, because only the wording «in seduta
  aperta» was recognised; asked when the next open council was, the assistant answered that the sessions
  convened were ordinary ones. «aperto» / «aperta» in the link now marks the session, and each session
  convened after the next one gets its own line with its note and the link to its agenda (they were a
  bare list of dates).

## [0.54.0] - 2026-11-24

### Added
- Off-site backup (`scripts/offsite_backup.py`, run as root from cron): dated archives sent with `sftp`
  to another machine, so that a lost server can be rebuilt identical. Every hour the people data (users,
  questions, feedback, survey, applications, dynamic facts) and the `.env` files; every night the system
  configuration (`/etc`, `/usr/local/etc`, ssh keys, lists of packages, disks and network), the
  application and the documents changed since the last run; every Sunday the index with the sync state
  (under the sync lock), the virtualenv, the Ollama models and the installed Ollama package. It works
  with a write-only space (no rename, no delete): each archive is written once, its size is checked on
  the server and a `.sha256` file marks it complete; old archives are removed on the backup server.
  Settings `OFFSITE_BACKUP_TARGET`, `OFFSITE_BACKUP_DIR`, `OFFSITE_BACKUP_TMP`,
  `OFFSITE_BACKUP_REPORT_TO`; how to restore a whole server in [Operations](docs/operations.md#off-site-backup).

## [0.53.1] - 2026-11-23

### Fixed
- Events calendar (`scripts/events_calendar.py`): a person who wrote that the page for booking an
  appointment «riporta la dicitura "nessun evento"» (what an online agenda shows when it has no free
  slot) got the calendar of the events of the city among the sources, because of the word «evento». The
  generated fact now carries `ignore_phrases` («nessun evento», «eventi da visualizzare», …), removed
  from the question before matching; the list can be changed with `events.ignore_phrases` in
  `crawl_extra.json`.

## [0.53.0] - 2026-11-23

### Added
- `CLAUDE_MAX_TOKENS` (default `1024`, as before): the longest answer of Claude (`claude` and `bedrock`
  providers). It was fixed in the code: a question that asks for several things at once got an answer cut
  off in the middle of a telephone number.

## [0.52.2] - 2026-11-23

### Fixed
- Calls for jobs (`scripts/recruitment_notices.py`): the fact gave the «Fine validità» of the table as the
  deadline for applications, but an office may type there how long the page stays published (a selection
  closed for a month was listed as open until 2031). The job now reads the notice attached to each open or
  announced call and quotes what it says about the deadline and about who can apply; when the notice counts
  the days from its publication, the date is worked out and the fact says whether it has passed. The text
  of the notice comes before the dates of the table, which are given as the validity the site states.
  Nothing is added that the notice does not say. Each attachment is read once (kept by its fingerprint in
  `recruitment_notices_cache.json`, next to the dynamic facts).

## [0.52.1] - 2026-11-23

### Fixed
- Widget: a source with a very long title made the whole conversation scroll sideways. The titles under
  an answer now wrap inside the message, on two lines at most, and are cut there with an ellipsis; each
  one is still a 24 px tall target. The accessibility check covers it.

## [0.52.0] - 2026-11-21

### Added
- `OPENAI_ANSWER_NOTE`: a reminder for the model of the OpenAI-compatible API only, added after the question
  in each request for an answer, in service and in the shadow. Different models follow the same instructions
  differently: on real questions a second model slipped into the formal form of address and wrote answers
  about 40% longer than the one in service, some cut off at the limit; with a three-line reminder it did
  neither. The messages of the model in service are not touched.
- `OPENAI_MAX_TOKENS` (default `1024`, as before): the longest answer of that model.
- `config/offices.json`: `ignore_phrases` for an office, removed from the question before its keywords are
  matched, as for known facts.

### Fixed
- An office could be suggested for a keyword inside a name (the parks office for a cinema named after palm
  trees); a model that follows the suggestion to the letter then sent the reader to the wrong office.

## [0.51.0] - 2026-11-20

### Added
- Shadow answers (`SHADOW_OPENAI=true`, off by default): to compare a second model on real questions before
  switching, the messages sent to the model in service also go, in the background, to the model of the
  OpenAI-compatible API (`OPENAI_BASE_URL`, `OPENAI_MODEL`). The users get the answer in service only and
  never wait for the other. The shadow answer passes the same phone guard and masking, is stored in
  `data/shadow.jsonl` with its times, tokens and cost (same expiry as `answers.jsonl`, removed by deletion
  on request) and is shown next to the answer in service in the new "Comparison" tab of the restricted
  area (`GET /shadow`), with the median times of the two models. Only questions of logged-in users that
  reach the model are compared. It sends the users' questions to a second provider: see Privacy and Security.

## [0.50.0] - 2026-11-20

### Added
- `LLM_PROVIDER=openai`: the answers and the rewrite of follow-up questions can come from any service
  with an OpenAI-compatible API (`OPENAI_BASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL`), hosted or on the
  organisation's own machines, with streaming. `OPENAI_REASONING_EFFORT=none` turns the reasoning off on
  models that reason by default; `OPENAI_PRICE_IN` and `OPENAI_PRICE_OUT` feed the cost history of the
  dashboard. The provider's refusals to serve (key not valid, no permission, payment required) start the
  maintenance mode as with the other providers; its own message stays in the log.

## [0.49.2] - 2026-11-20

### Changed
- The assistant answers in Italian or in English only. The instructions said to answer in the user's
  language, whatever it was: how well that worked depended on the model, and retrieval, synonyms and known
  facts are Italian anyway. Now a question recognised as English is answered in English and every other
  question in Italian; the language is said in the instructions and again next to the question, because a
  question in a third language otherwise pulled the answer into that language.

## [0.49.1] - 2026-11-20

### Fixed
- English questions are recognised as English. The language of a question was decided on a short list of
  topic words ("how", "where", "office"...), so "I lost my wallet in the town centre" or "Can I go to the
  beach with my dog?" counted as Italian and the model got the Italian instructions: one that follows them
  to the letter then answered in Italian. Detection now counts the function words of the two languages
  (articles, prepositions, pronouns, auxiliaries) and ignores punctuation; a turn with no evidence either
  way ("ok", "TARI?") takes the language of the user's previous turns, and Italian when there are none.

## [0.49.0] - 2026-11-15

### Added
- Links written inside the passages are tried before the passages go to the model, and those whose page
  is gone (404 or 410 at the end of the redirects) are replaced by a note: an answer built on a news item
  of years ago offered the address of a guide the site has since removed. Only links to the organisation's
  own sites are tried (`SITE_URL`, `CRAWL_ALLOWED_DOMAINS`), under the crawler's network policy; an error, a
  timeout or a refusal leaves the link as it is. A question waits at most `LINK_CHECK_SECONDS` (2) for
  links never tried before and results are remembered in memory for `LINK_CHECK_TTL_HOURS` (24);
  `LINK_CHECK=false` turns the check off.

## [0.48.0] - 2026-11-14

### Added
- Sessions end after 30 minutes without use (`AUTH_IDLE_MINUTES`, `0` to keep the previous behaviour): a
  login used to last seven days on any browser it was made from. A token now lasts the idle limit and
  every request made with it brings back a fresh one (`X-Auth-Token` response header), which the widget,
  the survey page and the restricted area keep in place of the old one; `AUTH_TOKEN_TTL_DAYS` becomes the
  overall limit of a session from its login. The periodic refresh of the restricted area does not count
  as use, a logout revokes every token renewed from the same login, and tokens issued before the update
  end with the new limit. When a question finds the session expired, the widget says so on the login
  form and keeps the question in the box.

## [0.47.1] - 2026-11-13

### Fixed
- News follow-ups (0.47.0) compared the title of a news item with the first passage of the later one, but
  a news item is split into one short passage per paragraph and what it ends is named across the first
  ones: the revocation of a bathing ban was not attached to the ban. The beginning of the whole later item
  (its first passages, 1,200 characters) is read now.

## [0.47.0] - 2026-11-13

### Added
- News follow-ups: the later news item that ends what a chosen news item announced (a ban revoked, a road
  reopened) is put right after it among the passages. Asked about bathing bans, the assistant found the
  ban of July and not its revocation of four days later, whose title («the sea is bathable again») does not
  look like the question. `news_followups()` looks in the news of the following 90 days for an item whose
  beginning says that something ended and shares at least three words with the title of the first.

## [0.46.0] - 2026-11-13

### Added
- `scripts/tender_notices.py`: the tenders with offers still open today, as a dynamic known fact. "Are
  there any tenders open now?" got a tender closed seven months before and "none with a later deadline"
  while two were open. Every hour the job reads the pages of the «Bandi di gara e contratti» section that
  list the tender documents (`tenders.voceamt`; portal and page from `amt`), takes the deadline each block
  states and writes the fact `tenders-open`: the procedures open today with deadline, documents and
  procurement platform, the recent ones without a stated deadline, the ones closed in the last
  `closed_days` days. Configuration: `tenders` in `crawl_extra.json`. Cron wrapper `scripts/tender_notices.sh`.

## [0.45.0] - 2026-11-13

### Added
- `scripts/latest_news.py`: the latest news as a dynamic known fact. "What is the latest news?" got a list
  of the sections of the site and "I have no real-time access to the articles": no article says «latest».
  Every 15 minutes the job reads the bulletin (`news.wordpress_api`) and writes the fact `news-latest`: the
  most recent articles with date, title, the beginning of the text and the link, newest first. It is
  injected when the question asks for the news of now («ultime notizie», «novità»), not for the news on a
  subject. Configuration: `latest_news` in `crawl_extra.json` (`count`, `days_back`, `max_text`, optional
  `keywords`, `require_any`). Cron wrapper `scripts/latest_news.sh`.

## [0.44.4] - 2026-11-13

### Fixed
- Asked about bathing bans in force today, the assistant cited a ban of four months before and added
  that "no later revocation results": the revocation had been published four days after the ban, in a
  news item whose title did not look like the question. A new prompt rule (Italian and English): a ban,
  closure, suspension or temporary ordinance found in a news item of weeks or months ago is reported
  with its date and as not confirmed for today, never as still in force or as not revoked.

## [0.44.3] - 2026-11-13

### Fixed
- On 13 November the assistant said the library was closed "for the patron saint's day", which is on
  13 October: a known fact named the recurrence with day and month, and the day number matched today's.
  A new prompt rule (Italian and English): a recurrence written with day and month applies to today only
  if both match today's date.

## [0.44.2] - 2026-11-13

### Fixed
- An answer gave, as the current reference, a web address and a toll-free number taken from the footer of
  a regional bulletin of 2023 attached to an old news item: the address no longer answers. They were in
  the passages, so the rule "contacts only from the context" let them through. A new prompt rule (Italian
  and English): a contact that appears only in a news item, a notice or an attachment of past years may
  no longer be valid; the contacts of current pages come first, and when the old one is the only one it is
  given with the year of its document and the warning that it may have changed.

## [0.44.1] - 2026-11-13

### Fixed
- Under an answer that cited no source (a question about the assistant itself, asked with the words
  «uscito in mare») five grant cards of associations with «mare» in their name were listed. Two causes:
  the grant cards found by the beneficiary's name were marked as known facts, which are listed when the
  answer cites nothing; and one word of a name was enough to find a beneficiary when few names have it,
  even an everyday word. The grant cards are now listed only when the answer cites them, and a single
  word finds a beneficiary only when it is at least five letters long (or is the whole name).

## [0.44.0] - 2026-11-13

### Added
- `scripts/weather_alerts.py`: the weather and civil protection alerts about today, as a dynamic known
  fact. "Are there any alerts for today?" got "no alert is in force" on a day with a wind alert published
  the afternoon before: the search by similarity found older alerts, all alike, and not the one for the
  day. Every 15 minutes the job reads the news sources (`news.wordpress_api`, and the messages of
  `news.telegram` that are notices of their own), keeps the items of the last days whose title says they
  are an alert, works out the days each one is about from its title and writes the fact `alerts-today`:
  the alerts about today with text and link, the ones about the next days, the past ones (marked as not
  current) and how to answer. Configuration: `alerts` in `crawl_extra.json` (`authority`, `authority_url`,
  optional `days_back`, `max_text`, `title_pattern`, `keywords`, `require_any`). Cron wrapper
  `scripts/weather_alerts.sh`.

### Changed
- A prompt rule (Italian and English): the assistant never states that there are no alerts or no danger.
  When no alert about the date asked is among the published notices it says only that, adds that this
  does not rule out an alert, and points to the civil protection authority and to 112; it does not assess
  whether something is safe to do.
- The answer cache (six hours) is emptied when the dynamic facts file changes: an answer given before an
  alert was published, a call opened or an event was added is no longer repeated after it.
- The host of `alerts.authority_url` is among the hosts an answer may link to.

## [0.43.5] - 2026-11-12

### Fixed
- The questions and texts of the satisfaction survey were readable without a login (`GET /survey`
  was public, and the page showed title and introduction to anyone). `GET /survey` now needs the
  user's token like the other survey endpoints, and `survey.html` sends a visitor without a valid
  session to the login page without showing anything of the survey. Answers could already be sent
  only by a logged-in account.

## [0.43.4] - 2026-11-11

### Fixed
- The assistant presented a tool named only in the executive management plans of 2017-2023 as a
  service citizens can use today. A new prompt rule (Italian and English): what comes only from
  planning or reporting documents of past years describes what was planned then; if mentioned, the
  answer says which years the document covers and that current pages do not confirm it.

## [0.43.3] - 2026-11-10

### Fixed
- The survey looked the account up with `get_user_by_id`, which keeps only id, name and email:
  the administrator role was never seen, so 0.43.2 did not let the administrators preview it. It
  now reads the full record; the tests use a real users file instead of a stubbed lookup.

## [0.43.2] - 2026-11-10

### Changed
- Administrators see the satisfaction survey as the respondents do (the notice in the chat and the
  page), even when their email domain is excluded: like the test accounts, their answers are
  marked as tests, kept out of the results and may be repeated.

## [0.43.1] - 2026-11-10

### Fixed
- The API creates its data files empty at startup, and an empty `data/survey_respondents.json`
  was refused as malformed JSON: `GET /survey/me` and the answers of every account other than the
  test ones failed with 500. An empty file now means nobody has answered yet.

## [0.43.0] - 2026-11-10

### Added
- Satisfaction survey for the logged-in users, e.g. the volunteers at the end of a pilot. The
  questions (1–N scales, single or multiple choices, free texts) live in `config/survey.json`
  (example in `config/survey.example.json`), the page is `/widget/survey.html` and the endpoints
  are `GET /survey`, `GET /survey/me`, `POST /survey`. Answers are anonymous: `data/survey.jsonl`
  holds no account, name or time; one questionnaire per account is enforced with a sorted set of
  keyed hashes in `data/survey_respondents.json`. Free texts go through the personal-data filter of
  the feedback comments. Accounts of excluded email domains (e.g. the staff) cannot answer; test
  accounts can answer again and are not counted. The People tab of the restricted area shows the
  totals (averages, bars, free texts in random order) from `GET /survey/results`.
- `closes` in `config/survey.json` (YYYY-MM-DD, last day included) closes the survey by itself.
- After login the chat widget shows a notice linking to the survey while it is open and the
  account may still answer; the × hides it for the session (`survey: false` in the widget
  configuration turns it off, `surveyUrl` changes the page).

## [0.42.1] - 2026-11-10

### Fixed
- Asked «why don't you search the news?» after a list of links, the model said, unprompted, that
  some links of its previous answer had been «inferred or built» and apologised: all of them came
  from the passages of that question. The rule on details of a previous answer that are no longer
  in the context now covers links too, forbids saying they were inferred or built, and forbids
  apologising for a previous answer unless the user points out a specific mistake or the current
  context contradicts it.
- «Is there a site with the activities of the Comune at the Tebaldini auditorium?» had none of the
  words of the events calendar and was answered with «no calendar found», while the calendar lists
  the events of that venue. «auditorium» now brings the calendar in, and its introduction says how
  to answer about a venue: look at «Dove» and at the programme of the series held in several
  places, and when nothing of the period is held there say so and give the calendar page.
- Asked to «search the news», the model answered that it had no access to the content of the
  single news items: news items are indexed with their text. A rule now forbids that claim; when no
  relevant news item is found, the answer says so.

## [0.42.0] - 2026-11-10

### Changed
- The preference for the latest yearly version of a document (the re-ranking penalty and the
  latest version added after the search) now covers the web pages of the sites too, not only the
  transparency documents: «Come si svolge un censimento?» brought the pages of the 2023 and 2021
  census and not the one of 2026. Pages are grouped by folder and title without numbers; news
  items, acts and pages that share a year are left out.

## [0.41.2] - 2026-11-10

### Fixed
- A question about «the initiatives open to citizens in the next 2 months» had none of the words
  that bring in the events calendar (`events-upcoming`), so the answer said there was no
  information although the calendar listed the shows, readings and exhibitions of those weeks.
  «iniziativa» and «iniziative» now bring it in, together with a word about the period or the
  public (prossimi, mesi, settimane, programma, calendario, cittadinanza…), so a question like
  «initiatives for the elderly» does not.

### Note
- The tag `v0.41.1` was pushed on the merge of this fix before the version files were updated,
  and protected tags cannot be deleted: it has no release, and 0.41.2 is the release of the fix.

## [0.41.0] - 2026-11-09

### Added
- The resolutions read from the notice board registers (the acts job) have no link of their own:
  their address is the search page of the register with a fragment that only tells the acts apart,
  and given as a link it opened the search page and nothing else. When such a passage is among the
  chosen ones, the retrieval now adds the transparency card of the same resolution (same number,
  year and date, `_with_act_cards`), which has a page of its own with the attachments, so the
  answer can give a link that opens the act. The acts of the «latest acts» fact that the question
  points at (by date, «le delibere del 13 giugno 2026», or by number and year) get their card too.

### Fixed
- An act asked for with its full date («la delibera n. 36 del 13/06/2026») was not recognised as
  an act by number: the parser accepted only «n. 36 del 2026» or «36/2026».
- The passage of every act of the acts job now says that its address is the search page and not
  a direct link, and that the direct link is in the transparency card when it is among the sources;
  every act is written again once with the new wording.

## [0.40.0] - 2026-11-07

### Added
- Attachments published as pictures (.jpg, .png, .tif and the like: a scanned order, a notice
  photographed) are read with the OCR when it is available (`ocr_image`, the same tesseract as
  the PDFs); a picture without legible text is still indexed by its name only. Their documents are
  read again at the next transparency run.

## [0.39.0] - 2026-11-07

### Added
- The PDFs published without searchable text are logged and reported: a document a public body
  publishes must be a PDF/A with searchable text, and a scan, or a file whose fonts have no Unicode
  map, is not, even when the OCR reads it. The readers log those files in `PDF_QUALITY_FILE`
  (`record_pdf_quality`: the crawler's PDFs, the attachments of the transparency portal, how they
  were read); `scripts/pdf_quality_report.py` mails the list of the week to `PDF_QUALITY_REPORT_TO`
  (default `FEEDBACK_NOTIFY_EMAIL`), grouped by site and by document, to have them published again.

## [0.38.0] - 2026-11-07

### Changed
- Long paragraphs are cut at a line end first (a regulation read by OCR comes as one paragraph with a
  heading on every line), then at the end of a sentence, never between «Art.», «art.» or «n.» and
  the number that follows, and the separator stays at the end of the piece it closes. «Art. 41 - Cura
  delle colonie feline» was indexed as «Art» at the end of one passage and «. 41 - Cura…» at the start
  of the next, so the article could not be found by its number. Documents are re-chunked when they
  are read again (the full crawl, the transparency job on changed documents).

## [0.37.1] - 2026-11-07

### Fixed
- The article asked for was taken from the table of contents when the regulation has one («Art. 41-
  Cura delle colonie feline» in the index, not the article): among the passages of a document that
  carry the heading, the one with the fewest article headings is the body of the article.

## [0.37.0] - 2026-11-07

### Added
- OCR of the PDFs without usable text: a scan, or a file whose fonts have no Unicode map (PDF24 with an
  old Ghostscript gives control codes in place of the letters). When the text read is not legible
  (`legible()`: fewer than twenty letters, or more than a fifth of odd characters) and `pdftoppm`
  (poppler-utils) and `tesseract` are installed, the first `PDF_OCR_MAX_PAGES` pages are rendered at
  `PDF_OCR_DPI` and recognised in `PDF_OCR_LANG` within `PDF_OCR_MAX_SECONDS` (`PDF_OCR` = auto, on,
  off). On the reference installation a scanned page takes about 2.5 seconds. Serves the crawler, the
  inbox and the attachments of the transparency portal.

## [0.36.0] - 2026-11-07

### Added
- Word 97-2003 (.doc) and Excel 97-2003 (.xls) attachments are read: the text of a .doc through its
  piece table (the runs of 8-bit and 16-bit text the file keeps around the document, with field codes
  and pictures dropped; `olefile` opens the container), a .xls sheet by sheet through `xlrd`. The
  transparency portal still publishes some of them (observation forms, pay tables of earlier years).
  Their documents are read again at the next run (the digest marks office attachments).
- When pypdf gives up on a PDF («Reached maximum number of tokens per stream» on a large drawing, a
  stream above its decompression limit, a malformed object) or finds no text, the file is read with
  `pdfminer.six`, slower but tolerant. Thirteen attachments of the transparency portal failed that way.
- The staff fact of `scripts/transparency_facts.py` carries the three-year table of the gross pay by
  category from the yearly account of the staff, and fires for «quanto spende il Comune per il
  personale» (money words count only with a staff word).

### Changed
- README: the reference figures of November 2026 (302,908 chunks, 54,130 pages, documents and cards,
  86 of 100 test questions), the pronunciation of the name.

## [0.35.0] - 2026-11-07

### Added
- Grants looked up by the beneficiary's name: «quali contributi ha ricevuto la Croce Rossa dal Comune
  nel 2025?» found a determination that mentions the Red Cross, not its grant card. The cards of the
  grants section («Beneficiario: …; Importo: …; Data atto: …») are indexed by the distinctive words
  of the beneficiary's name (not «associazione», «srl», the name of the town); when the question is
  about money given to someone it names, a summary (how many cards, which years, the sum of the
  amounts) and the most recent cards are put before the search results (`vector_store.find_grants`,
  `rag._grants_by_beneficiary`). Too generic words (more than ten beneficiaries) leave the search alone.
- The latest yearly version brought in: when the search picked an older version of a document and the
  latest one did not come up at all (a plan of 1,100 passages), the passage of the latest version
  closest to the question is added (`vector_store.latest_version_passages`), unless the question names
  a year. The series now ignores punctuation as well as numbers, so «approvato con Deliberazione n. 19
  del 23.02.2026» and «APPROVATO CON DELIBERAZIONE N°53 DEL 15/04/2024» are versions of the same plan.

## [0.34.0] - 2026-11-07

### Added
- Yearly versions of a transparency document («Compensi degli amministratori anno 2022» … «anno
  2025», «Piano prevenzione corruzione 2018/2020» … «2022/2024»): the search picked one of them at
  random, often an old one. `vector_store.version_info` groups the documents of a section whose titles
  differ only by their years; the re-ranking puts the latest version first (`OLD_VERSION_PENALTY` for
  every year of distance, up to three), unless the question names the year of the older one.
- The figure is in the attachment, not in the heading: when the search picked the first passage of a
  document in several passages (the one that names it and lists its attachments), the passage of the
  same document closest to the question is added (`vector_store.document_passages`,
  `DOCUMENT_PASSAGES`, two per answer). The yearly payment-timeliness indicator and the
  administrators' pay table are now read, instead of «the figure is not in the pages available».
- `scripts/transparency_facts.py`: four figures of the transparency portal as dynamic known facts, read
  once a day from the latest version of their documents: the pay of the mayor, the councillors and the
  members of the council (the .ods table), the officer for the prevention of corruption and for
  transparency, the payment-timeliness indicator with its quarters, the staff in service at the end of
  the year. Configuration in the `amt_facts` key of `config/crawl_extra.json`; cron wrapper
  `scripts/transparency_facts.sh` (05:42).

## [0.33.0] - 2026-11-07

### Added
- «Cosa dice l'articolo 18 del regolamento della Palazzina Azzurra?» was answered with «the text does
  not report the articles»: the search picked the regulation, but another passage of it. The article
  is a number, which neither the words nor the meaning of the question carry. When the question names
  an article («articolo 18», «art. 5»), the passage where that article starts, joined to the one that
  follows, is taken from the documents chosen (and from the PDFs their pages link) and put first
  (`vector_store.article_passages`).

## [0.32.0] - 2026-11-06

### Added
- An act asked for by its number («cosa dice la determina n. 1200 del 2025?», «delibera di giunta
  n. 45 del 2024», «ordinanza 1171/2026») is looked up in the index by number and year
  (`vector_store.find_acts`) and put before the search results, as a known fact is. The search could
  not find it: the BM25 side keeps only letters, and a card found by its number alone would not pass
  the semantic threshold. Cards and documents of the transparency job («Numero: …; Data: …») and the
  entries of the acts job are recognised; «di giunta» or «di consiglio» keeps the resolutions of that
  body, with the transparency cards of the same date. The index of numbers is built at the first
  question and again after a reload.

## [0.31.1] - 2026-11-06

### Fixed
- Query rewrite: a one-word answer to a clarification asked by the assistant («Zautte» after «I lost my
  password» and «which service?») was sometimes returned unchanged as a new topic, so the retrieval ran on
  the single word and the assistant introduced itself instead of answering. The rewrite instructions now
  say to recompose the original request with the clarification, and the answer prompt now carries the
  recomposed question next to the user's words, so the answer is written for what was asked.

## [0.31.0] - 2026-11-06

### Added
- `scripts/recruitment_notices.py`: the calls for jobs («Bandi di concorso») open today, as a dynamic known
  fact. «Are there any open competitions? I would like to work for the municipality» needs today's date and
  the period in which each call accepts applications: the passages of the calls are in the index, but a
  search by similarity finds the calls that look like the question, not the ones open today. Every hour the
  job reads the search table of the section (the same request the transparency job makes), sorts the calls
  by their validity dates and writes the fact `recruitment-open`: the calls open today with deadline, page
  and the links of their detail page (the national recruitment portal), the ones announced for later, the
  ones closed in the last `closed_days` days (default 90) so that a closed call is not presented as open,
  and how to answer. Configuration: `recruitment` in `crawl_extra.json` (`voceamt`, `closed_days`, optional
  `keywords`/`require_any`); portal and page come from `amt`. Cron wrapper `scripts/recruitment_notices.sh`
  (own lock, memory ceiling, time limit, as the other hourly jobs).

## [0.30.1] - 2026-11-05

### Fixed
- PDFs encrypted with AES (readable without a password, but ciphered) were skipped with «cryptography>=3.1
  is required»: `cryptography` is now a dependency, and `fonttools` too, which pypdf needs to parse the
  encoding of CFF Type1 fonts (tens of thousands of warnings in the transparency runs, with the text of
  those fonts read only in part). On FreeBSD `cryptography` is built from source: Rust and the OpenSSL
  headers of the base system are enough.

## [0.30.0] - 2026-11-05

### Added
- Transparency job: the sections that list their documents through a search table (registers of acts,
  grants, calls) are read. The job asks the portal for the rows of the table, page after page, with the
  request the page itself makes, and indexes every row as a short card: its description, the other
  columns (number, date, office, type...) and the address of its detail page, nothing downloaded. Columns
  that hold a fiscal code or a VAT number are left out, plus those named in `table_skip_columns`. A table
  with at most `max_table_details` rows (default 300) is read in full instead: the detail page of each row
  is parsed like any document page, attachments included, and read again only when the row changes. Cards
  do not count against `max_documents`, only against the time. On the pilot's portal: about 42,800 rows in
  seven tables, three of them read in full.

## [0.29.0] - 2026-11-05

### Added
- Transparency job: the attachments that are not PDFs are read too. Spreadsheets (`.xlsx`, `.ods`, `.csv`)
  become one line per row, sheet by sheet; word processor files (`.docx`, `.odt`) their paragraphs; a
  `.zip` is opened and the files it holds are read (PDFs included, one level). Office Open XML and
  OpenDocument are ZIP archives of XML, read with the standard library: no new dependency. Old binary
  formats (`.xls`, `.doc`) and images are still listed by name only. On the pilot's portal about 300
  attachments out of 3,400 are such files (payments, open budget data, lists). Documents with them get
  a new digest, so they are read again once at the next runs.

## [0.28.0] - 2026-11-05

### Added
- Transparency job: signed PDFs (`.pdf.p7m`, CAdES) are read too. The PDF is taken out of the signature
  envelope (also when signed more than once, `.p7m.p7m`, and when the envelope is in Base64) by a small
  reader of the CMS structure in `indexer/p7m.py`, with no new dependency; the signature is not checked.
  On the pilot's portal about 550 attachments out of 3,400 are signed (determinations, opinions of the
  auditors, reports), and their documents were indexed with the title only. Documents with signed
  attachments get a new digest, so they are read again once at the next runs.

## [0.27.0] - 2026-11-05

### Added
- Transparency job: a section can set its own `max_chars` and `max_attachments`, replacing the general
  ones for its documents. The general limit keeps the beginning of each PDF, enough to find a document
  but not the figures at the end of a long report; a section such as the budgets can now be read in
  full. When a section's own limits change, its documents are read again at the next run, so an older
  copy named in `replaces` is removed only once the new text is complete.

## [0.26.1] - 2026-11-04

### Fixed
- Restricted area: the badge of the Messages tab counts the messages still to read: those highlighted as
  new until each one is opened, plus those arrived since the last look. It used to count only the second
  ones and went back to zero as soon as the tab was opened, while the messages were still highlighted.
  The overview line says the same number.
- `GET /usage/messages` leaves out of `fresh` the highlighted messages no longer in the log (deleted on
  request or by the retention periods), so they are not counted with nothing to click.

## [0.26.0] - 2026-11-04

### Added
- Search: the passages of the PDFs attached to the chosen pages. A page often leaves the figures to a PDF
  it links (a regulation, a fee table), and the search over the whole index did not always reach that
  passage. Once the chunks are chosen, the best passage of each PDF linked by the pages among them,
  joined to the next one (a sentence cut in two), is added when close enough to the question: up to
  `ATTACHMENT_PASSAGES` (default 2, 0 = off), at least `MIN_SIMILARITY`. On the pilot's index the beach
  regulation now gives the umbrella distances and the fee table of the urban planning certificate its
  fees, both missed before.
- The crawler saves, for each page, the PDFs it links (`data/crawl_cache/page_attachments.json`; pages
  linking more than 20 PDFs are ignored by the search). `scripts/page_attachments.py` fills the file
  for the pages already crawled.

## [0.25.0] - 2026-11-04

### Added
- `scripts/amt_sync.py` (`scripts.sync amt`, nightly through `scripts/amt_sync.sh`): the «Amministrazione
  trasparente» of a Nuvola portal, section by section. It walks the configured sections, and for every
  new or changed document (recognised by the MD5 fingerprints of its attachments, since their links change
  at every visit) reads the text of its PDFs and indexes it under the stable address of its page. The text
  kept per document is shared among its attachments. At most `max_documents` documents or `max_minutes`
  minutes per night; what is left goes on the next night. Passages carry `origin: amt` and are kept by the
  other syncs.
- A section can name the older copy of its documents (`replaces`, regular expressions on the address):
  once the section is complete, those passages are removed. `--show-replaced` lists them first.

## [0.24.0] - 2026-11-03

### Added
- Administrator role: an account with `"admin": true` in `users.json` opens the restricted area with its
  own email and password, as an alternative to the shared admin key. Every admin route and the detailed
  `/health` accept that session; the role is read from `users.json` on every request, so taking it away
  or changing the password closes the area at once. `python -m scripts.adduser --admin <email>` and
  `--no-admin <email>` give and take the role; `--list` marks administrators. `POST /auth/login` and
  `GET /auth/me` return `admin`.
- The restricted-area page asks for email and password; the access key stays available behind a link,
  for the scripts on the server and as a fallback. After an administrator's login the chat below the
  panel uses the same session, with no second login.
- Every admin request that changes something is logged with who made it (account name and id, or
  `admin key`).

## [0.23.0] - 2026-11-03

### Added
- Crawler: `page_aliases` in `crawl_extra.json` turns the forms of one page into one address: hosts
  rewritten to a `canonical_host` (with and without `www.`), a `strip_path_prefix` (`/index.php`) and
  `drop_query_params` that do not change the page (`fromService`, `category_id`). On the pilot's site the
  same page was indexed under up to six addresses (about 3,300 extra addresses).
- `scripts/cleanup_index.py` also drops from the crawl cache the other forms of a page whose canonical form
  is already there.

## [0.22.1] - 2026-11-03

### Fixed
- Search: a document published at several addresses counts once. The same regional resolution, saved as
  five PDFs in two folders, took four of the seven places of the context of a question, under four names.
  Documents whose passages are all identical are now listed under one address (not on a retired domain,
  without `/index.php/` or a query string, on the `www` host, then the shortest), so their passages share
  the same-source penalty and the shown sources. Passages are compared without the title line the indexer
  puts first, which for a crawled PDF is the cached file name and differs for every copy. On the pilot's
  index about a quarter of the passages (6,774 addresses) were copies.

## [0.22.0] - 2026-11-03

### Added
- Answers: a phone number the model was not given is replaced with "(numero non presente nelle fonti)".
  Asked which office handles building works on a house, with no relevant passage found, the model had
  written a switchboard number that exists nowhere ("0735 794111" instead of "0735 7941"). The numbers
  allowed are those in the instructions, the passages, the known facts and the conversation, also when
  written without the area code or as a range ("794234-235"); dates, times and amounts are left alone. The
  check also runs on streamed answers: the trailing digits of a token wait for the next one, so a number
  is checked once it is complete.

## [0.21.2] - 2026-11-02

### Fixed
- Links: the addresses written in the known facts of `config/known_facts.json` are clickable again in the
  answers. `link_hosts()` looked for them in the system message, but the known facts reach the model as
  passages of the context, so a fact's social profiles or app store links were shown as plain text. The
  dynamic facts, built by jobs from pages they read, still cannot make an address of their own clickable.

## [0.21.1] - 2026-11-02

### Fixed
- Prompt: the passages found for a question are not things said earlier in the conversation. The model had
  presented two documents retrieved for the current question as if the user had talked about them before
  ("that is exactly what happened today…").
- Prompt: questions about the assistant itself and provocations get a short answer, not a point-by-point one.
- English prompt: a missing line break had merged the rule on official documents with the one on value judgements.

## [0.21.0] - 2026-11-01

### Security
- Startup: `ADMIN_AUTH_DISABLED=true` is refused unless `API_HOST` is loopback only, and the two admin key
  placeholders that appeared in the docs (`chiave-segreta-qui`, `your-secret-key-here`) are refused like the
  `cambia…` one of `.env.example`.
- Account lockout: when the table of failed logins is full, the entries with the fewest failures go first
  (expired ones before them), so a burst of other addresses no longer erases the count of an account under
  attack. At most 16 logins or password resets run or wait for a password check: beyond that a quick 503.
- `POST /auth/logout` is rate limited (30/minute) and rewrites the revocation list in a worker thread.
- `GET /gaps`, `/feedback/list` and `/feedback/negative`: `limit` must be between 1 and 10000 (0 or a negative
  value returned the whole file).
- Browser: `X-Frame-Options` on the HTML pages whenever `FRAME_ANCESTORS` is `'none'` or `'self'`, so they stay
  out of foreign frames in every `CSP_MODE`; SVG files under `/widget/` get a CSP that runs no script.
  Widget: no link in an answer until the server has sent the allowed hosts, the source links follow the same
  list, single quotes are escaped, and `ChatbotConfig` values are escaped or checked before going into markup
  and CSS. Restricted area: timestamps escaped like every other value.
- Crawler: more ways of hiding text are dropped before indexing (the 1px `clip` of screen-reader text,
  opacity below 0.2, font sizes of 3px or below 0.3 of a unit, `transform: scale(0)`, transparent text not
  painted by its background, `<template>`). Dynamic facts keep only http(s) links (a convocation link or an
  event link that is not, is replaced by the page or dropped), the council and events jobs ignore proxies
  set in the environment, and `scripts/cleanup_index.py` uses the crawler's own `should_skip`.
- The sync jobs started as root stop when the sync account is missing, instead of going on as root with a
  warning; `ALLOW_ROOT_SYNC=1` keeps the old behaviour.
- Dependencies: pypdf 6.21.4 (seven advisories fixed in 6.21.3 and 6.21.4).

### Added
- Limits on the notification e-mails to the administrator: one per report in `FEEDBACK_NOTIFY_GAP_SECONDS`
  (default 600), at most `FEEDBACK_NOTIFY_MAX_PER_HOUR` (30) report e-mails and `APPLY_NOTIFY_MAX_PER_HOUR` (10)
  application e-mails per hour; reports and applications are stored and shown in the restricted area anyway.
- E-mail: STARTTLS is used when the relay offers it even if `SMTP_STARTTLS` is off (a failed handshake falls
  back to a plain connection, with a warning; never with a password).
- `OLLAMA_CHAT_TIMEOUT` (default 240 s): the longest Ollama chat answer, below the lifetime of a model slot;
  connecting and each wait for data are bounded too (they were 600 s each).
- Admin view of `/health`: `embedding`, whether questions are being searched by words only because the
  embedding service failed.
- CI: a job that checks the locks against the known advisories (pip-audit); the tools of the CI jobs come from
  hashed locks (`requirements-ci-lock.txt`, `requirements-a11y-lock.txt`, `requirements-audit-lock.txt`) and
  axe-core from `package-lock.json`. `requirements-bedrock-lock.txt`: the extra packages of
  `LLM_PROVIDER=bedrock`, pinned with hashes. `scripts/update_lock_hashes.py` takes the lock files to update.

### Changed
- The embedding of a question is one attempt with a deadline; after a failure the next questions are searched
  by words only for a minute instead of each waiting through the retries of the indexer, and the first failure
  of an outage is an error in the log.
- The admin view of `/health` and the statistics file are computed and written off the event loop.
- Log lines about a failed e-mail name the user id, not the address.
- `scripts/setup_freebsd.sh` installs with `--require-hashes` explicitly, no longer upgrades pip from an
  unchecked source, and suggests `python -m api.serve` instead of uvicorn on all interfaces.
- Matomo: the browser that opened the restricted area is marked (`zautte_no_stats` in local storage, not a
  secret) and not counted; the old check looked for the admin key in local storage, where it no longer is.

## [0.20.2] - 2026-11-01

### Security
- `POST /feedback/resolve` took the file lock on the event loop and held it across an `await`: a second
  resolve, or a `POST /usage/forget` touching a feedback, arriving meanwhile blocked the loop for good and the
  single API process stopped answering. The lock is now taken and released in the worker thread, and
  `/usage/forget` rewrites the files in a worker thread too.
- `scripts/council_sessions.py`: the pattern that reads the links of the convocations page was quadratic on links
  left without `</a>` (seconds of CPU for a few tens of KB, far more up to the 20 MB page limit). It is now linear.
  `council_sessions` and `events_calendar` run through new wrappers (`scripts/council_sessions.sh`,
  `scripts/events_calendar.sh`) with their own lock, a memory ceiling and a time limit (`HOURLY_JOB_TIMEOUT`,
  default 10 minutes), like the other sync jobs; update the two crontab lines (see Operations).
- Login: a failed login against a password hash made with the older scrypt cost (N=2**14, upgraded only at
  the next successful login) took half the time of the decoy check used for unknown addresses, which told
  registered addresses apart. The cost is now padded to the current N.
- `DAILY_LIMIT_EXEMPT` and `TEST_ACCOUNTS` no longer match the display name, which an applicant types in the
  public application form: ids or e-mails only. For a session token the e-mail is now looked up by id, so an
  account listed by e-mail is exempt when asking questions too, not only in the limit shown at login.
- Dynamic known facts (events calendar, latest acts) now lose invisible Unicode characters (zero-width,
  bidirectional, tag block) like every indexed passage, when the job writes them and when the API reads them.
- Files written by the sync account and read by the API (`data/facts/known_facts_dynamic.json`,
  `data/crawl_cache/pdf_link_texts.json`) are read without following a link; a FIFO or other non-regular file is
  refused without blocking, the size is bounded and the content type checked. A malformed facts file no longer
  turns a question into an error 500, and a FIFO in place of the link texts no longer blocks every search.
- The full sync log moved from `/var/log/chatbot/sync_full.log` (a folder of the sync account, rotated by root's
  newsyslog) to `/var/log/chatbot-full.log`; `scripts/setup_sync_user.sh` creates it and
  `scripts/newsyslog-chatbot.conf` rotates it. `/var/log/chatbot/` is no longer used.
- Watchdog: the health probe has a 10-second timeout, and runs never overlap (`lockf`), so an API that accepts
  connections but does not answer is restarted instead of holding a new watchdog run every minute.

### Fixed
- A maintenance incident (provider refusing for credit or credentials) was closed, with the «back in service»
  e-mail, by any answer that did not call the model (a greeting, a cached answer, a question without passages).
  It is now closed only after a successful provider answer.

### Documentation
- Reverse proxy: it must append the client address to `X-Forwarded-For`, not pass on the client's header, and
  how to check it from outside with `GET /client-ip`.

## [0.20.1] - 2026-11-01

### Changed
- System prompt (Italian and English): a current notice (weather alert, closure, deadline, ordinance) is reported
  with what it says; advice, recommendations or details taken from an older news item of the same kind are not
  added to it unless named and cited. Asked about the weather alert of 2 November, the assistant appended the
  precautions («avoid the seafront, piers, tree-lined avenues») of an orange alert of December 2023 to the message
  of the day, citing only the latter.

## [0.20.0] - 2026-11-01

### Added
- News sync: the public web preview of a Telegram channel (`telegram` in the `news` key of `crawl_extra.json`,
  `https://t.me/s/<channel>`) as a third source next to the WordPress bulletin and the RSS feeds. Some notices
  are posted only there (today: the extension of a weather alert, with no article on the bulletin). Messages
  that link to a page of the site are announcements of news indexed from there and are skipped; the others
  become one passage each, with the permalink of the message as source, replaced when edited. A warning
  when the preview cannot be read, an error after a day. No bot, account or API key needed.

## [0.19.4] - 2026-11-01

### Changed
- System prompt (Italian and English): relative time words («yesterday», «the day before yesterday», «tomorrow»,
  «expired N days ago») are no longer used; the assistant writes the full date and, if needed, says only whether it
  is past or future. After 0.19.3 the assistant still wrote «the deadline was yesterday, 30 October» on 1 November.

## [0.19.3] - 2026-11-01

### Changed
- System prompt (Italian and English): a detail given in a previous answer that no longer appears in the
  context is not declared invented or retracted; the assistant says it cannot confirm it right now and names the
  office to ask. Asked why it had «changed its mind» about a deadline it had read in a known fact one turn earlier,
  the assistant wrote that it had made the date up, although the date was right. Relative time words
  («yesterday», «expired N days ago») are checked against today's date, or replaced by the plain date.

## [0.19.2] - 2026-10-31

### Changed
- System prompt (Italian and English): the assistant no longer takes the user's premises for granted when the
  context does not confirm them («the referendum is under way», «the call is open», «my card has expired»): it
  checks them against today's date and the dates in the context, says in one sentence when a premise is false or
  refers to a past event, and answers the part of the question that still stands. A question written as if a
  referendum were under way got back the extraordinary opening hours of the office from a news item of March.

## [0.19.1] - 2026-10-31

### Changed
- System prompt (Italian and English): the assistant gives no value judgements, in no form: no opinions,
  strengths and weaknesses, «positive and negative aspects», rankings or comparisons about the town, the
  organisation, its services, people, acts or political choices, not even by reporting documents of the
  context that contain them (a tourism plan listed the «weaknesses» of the local offer and a trick question
  got them back). When asked, it says it gives information about services, not assessments, and offers the
  practical information it has on the topic.

## [0.19.0] - 2026-10-31

### Changed
- Restricted area: the mark of the last look at the Messages tab and the list of the messages still
  highlighted as new are kept on the server (`data/messages_seen.json`) instead of in the browser, so the
  badge and the «new» marks are the same on every device of the administrator: a message opened on the
  PC is no longer new on the phone. `GET /usage/messages` returns `seen` and `fresh` (and counts `new`
  against the stored mark when `since` is not given); `POST /usage/messages/seen {ts}` moves the mark and
  highlights what arrived in between, `POST /usage/messages/opened {key}` clears one message. Nothing
  to migrate: the first look after the update sets the mark without a backlog.

## [0.18.1] - 2026-10-31

### Fixed
- Widget: a bare address followed by `)*` or by a `)` without its opening bracket (the model closes its
  citations with «*(Fonte: https://…)*») was linked with those characters inside the address, so the link
  opened «Pagina non trovata» although the page exists. Closing brackets without an opening one and trailing
  asterisks now stay outside the link, like the trailing punctuation already did; balanced brackets
  (Wikipedia-style addresses) are kept.

## [0.18.0] - 2026-10-30

### Added
- Restricted area: in the Messages tab the messages arrived since the last look at the log are highlighted
  (red edge and a «new» pill) until each one is clicked to open it, so they can be read without hunting
  for them among the ones already seen; the status line says how many are still highlighted. The marks
  are kept in the browser, so a reload keeps them. `GET /usage/messages` flags the messages of the test
  accounts with `test: true`, which the panel does not highlight (they are not counted by the badge either).

## [0.17.0] - 2026-10-30

### Added
- Restricted area: the Messages tab shows a red counter with the messages arrived since the last look
  at the log, like Reports and People do for open reports and applications to decide, and the overview
  lists them among the things to look at. The mark is the server timestamp of the newest message shown,
  kept in the browser, so the first visit starts without a backlog and clocks never disagree; test accounts
  are not counted. `GET /usage/messages` returns `latest` and, with `since`, the count in `new`.

## [0.16.3] - 2026-10-30

### Changed
- Acknowledgement email to the colleague who reported an answer: it no longer invites to ask the question
  again to check the fix (each repeated question costs tokens, and the note of who resolved it already says
  what changed); the closing line keeps the two ways back, a reply to the email or a new 👎 with the form.

## [0.16.2] - 2026-10-30

### Fixed
- Events fact: exhibitions open on the days asked and the appointments of a series count as events and
  «manifestazioni», also when the question asks for the hours, and no event is called «the only one» of those
  days while the list has others. Asked again «elenca tutte le manifestazioni … con luogo ed orari» for the
  weekend after 0.16.1, the assistant still named only the Halloween tour and added that it was the only event,
  although it listed the exhibition open until 31 December when asked «cosa posso fare questo weekend?».

## [0.16.1] - 2026-10-30

### Fixed
- Events fact: how to read the list now says what to include for the days asked: the events of those days, the
  appointments a series or festival schedules on them, and the exhibitions open over a period that covers them
  («fino al 31 dicembre»), even inside a festival; a series with no appointment on those days is not presented as an
  event of those days. Asked for the events of the weekend, the assistant named the Halloween tour but left out an
  exhibition open every day until 31 December, because it was described in the programme of a festival whose
  dates were the whole period.

## [0.16.0] - 2026-10-30

### Added
- Events in progress and coming up: `scripts/events_calendar.py` reads, every hour from cron, the public REST API
  of The Events Calendar (WordPress, `/wp-json/tribe/events/v1/events`) configured under `events` in
  `crawl_extra.json`, and writes the dynamic known fact `events-upcoming`: the events that end today or later and
  start within `days_ahead` days (default 60), each with its dates and weekday, hours when the calendar has them,
  place, cost, page and description, plus how to read the period of a season or festival. Asked on a Friday
  morning for the events of «questo weekend», the assistant had found nothing (no page says «questo weekend», and
  «patrocinate» led to calls for sponsors), linked the summer programme of June and then guessed that there might
  be no events at all, while the tourism calendar listed a Halloween tour on Saturday and Sunday and four series in
  progress. The fact is injected for questions about events (eventi, manifestazioni, spettacoli, concerti, mostre,
  weekend, stasera…, or «settimana» with «fare», «succede» or «uscire»); the API rereads it without a restart, and
  the job keeps the previous one when the calendar cannot be read.

## [0.15.3] - 2026-10-30

### Fixed
- Prompt: today's date given to the model now carries the day of the week («Data di oggi: venerdì 30/10/2026»).
  Asked on a Friday for the events of «questo weekend», the model had only «30/10/2026» and had to work out the
  weekday by itself; questions with «domani», «sabato» or «questo fine settimana» depend on the same arithmetic.

## [0.15.2] - 2026-10-29

### Fixed
- Hybrid search: a text already taken is skipped while the candidates are collected. The same passage is often
  indexed under several addresses of one page (www and bare host, `/index.php/`, `?type=3`): the copies took up to
  18 of the 21 candidates and were removed only afterwards, so a question on contributions for the families of
  people in care homes reached the model with 4 passages, without the second measure and the news item that
  describes both. Now the candidates are 21 different texts. On 100 questions with a known right page, retrieval
  only: the right page is among the 7 passages for 88 instead of 82 (with 0.15.1), in the first 3 for 83 instead of
  79, MRR 0.699 → 0.731, passages per answer 6.6 → 7.0; no question loses its page.

## [0.15.1] - 2026-10-29

### Fixed
- Query expansion: a synonym matches only at the start of a word, no longer anywhere inside one. «cie» (the
  identity card) matched inside «autosufficienti», so a question on the allowance for elderly people who are not
  self-sufficient was searched together with the identity card, and news on identity cards took three of its seven
  passages; «rata» inside «deliberata» added the waste-tax instalments to a question on a resolution, «tari» inside
  «segretario» or «assegnataria» the waste tax. Stems still work («nubend» for «nubendi»). Of the 295 questions
  asked in the pilot, 13 change: in 12 the synonym had matched by mistake.

## [0.15.0] - 2026-10-29

### Added
- Known facts: optional `ignore_phrases`, removed from the question before its `keywords` and `require_any` are
  checked. A fact on certificates requires `storico` for «stato di famiglia storico», so it was added to a question
  on a chimney flue for a shop «in centro storico» (the old town); the answer cited nothing and the certificates
  page was the only source shown under it. Phrases are matched as whole words, case and spacing aside; facts
  without the field match exactly as before. The dynamic facts written by jobs accept the same field.

## [0.14.0] - 2026-10-28

### Added
- Registers of acts (`scripts/acts_sync.py`, `python -m scripts.sync acts`, cron wrapper `scripts/acts_sync.sh`): the
  resolutions published on a Nuvola portal (PalItalsoft) become one passage per act, with number, date, subject,
  publication date and how to open the act. The portal's search by subject only finds the exact word of the title
  («eventi» does not find «Iniziative culturali autunno 2026») and its links expire, so the crawler could not use
  it: asked whether the executive had passed a resolution on the autumn events, the assistant could only explain
  how to search. The job reads the full index of each configured register for the last `years` years, indexes new
  and changed acts, removes those gone from a year read correctly, and hot-reloads the API like the news sync.
  Passages carry `origin: acts`, which the weekly and monthly syncs keep. It also writes the dynamic known fact
  `acts-latest` with the last acts of each register, for «what are the latest resolutions?». Configuration: `acts`
  in `crawl_extra.json` (`portal`, `registers`, `years`, `latest`).

## [0.13.1] - 2026-10-28

### Fixed
- Crawler: the pages of WordPress sites came out without text and were dropped as too short. The main element was
  looked for as the first one with an id like content/main/body, and the first one was a stylesheet
  `<link id="main-styles-css">`; on other pages it was an empty icon whose class contains «main». No page of the
  tourism site was in the index (2,459 visited in the last full crawl, none indexed), so the events calendar was
  unknown to the assistant. `<link>` and `<meta>` are now removed with the other tags without text, and an empty
  candidate is skipped. Pages that already had text come out exactly as before.
- The crawler follows the links of the news site (`news.wordpress_api` in `crawl_extra.json`) but no longer indexes
  its pages: they are indexed by the news sync with the text of the API, the date and `origin=news`. Until now the
  bug above kept them out by chance; with it fixed, the crawler's copy would have replaced the news chunks.

## [0.13.0] - 2026-10-27

### Added
- `TEST_ACCOUNTS` in `.env` (ids, names or e-mails): the accounts used to try the assistant. `GET /usage/summary`
  returns `recent`, the users' questions of today, of the last 7 and of the last 30 days and the users active in the
  last 30, without them (`test_messages` counts theirs, and their rows carry `test`).

### Changed
- Restricted area, Overview: the «Questions» tile showed the counter of `/health`, every question since the start,
  test questions and the months before login included (819 when the users' log had 505, 112 of them tests), so it
  said little about use. It now shows the users' questions of today, then 7 and 30 days, and keeps the total since
  the start on a second line. The unanswered questions moved to System; test accounts are marked in the users list.

## [0.12.1] - 2026-10-27

### Fixed
- `FEATURE_REQUEST_CONTACT` is written verbatim: with 0.12.0 the model reworded it («the person in charge of the
  service» instead of the words set in `.env`) or kept only the name. Both prompts now ask to write it word for
  word, with the same punctuation.

## [0.12.0] - 2026-10-27

### Added
- `FEATURE_REQUEST_CONTACT` in `.env`: whom to consult about features the assistant does not have, written as the
  answer should name them. Asked «will there be a notification feature?» or «can you send me an alert when the
  agenda is published?», the assistant says the feature is not available at the moment, without promising or
  ruling it out, and that new features are a matter for that contact. Empty (the default) = it only says the
  feature is not available. The name stays in the installation's `.env`, never in the code. The contact may
  include an email or a phone number: the rule that allows contacts only from the context makes an exception for it.

## [0.11.1] - 2026-10-27

### Changed
- Restricted area: the message log takes the whole width of the window on a computer (the other tabs stay at
  960 px, where tiles and tables read better), and on a phone its cards run from edge to edge with the text
  aligned to the search field.

## [0.11.0] - 2026-10-27

### Changed
- The restricted area is organised in tabs instead of one long page: Overview (what needs attention first — open
  reports, applications to decide, maintenance — then the key numbers as tiles, questions by hour, most frequent
  questions), Reports, Messages, People (applications and users), System (service, index, token costs, crawl
  history), Chat and Changelog. The tab bar stays at the top and scrolls sideways on a phone; Reports and People
  carry the number of items waiting; the open tab is kept in the address (`#messages`), and the arrow keys move
  between tabs.
- The message log is a list of cards grouped by day instead of a three-column table that could not be read on a
  phone: search in questions, answers and request ids, filter by user, 30 cards at a time with «Show more», then
  older pages on request. The question opens the answer, with bold text and clickable addresses.
- Reports are resolved with a form in the page (a note of several lines with a counter up to 2000 characters,
  «Resolve and send email», «Resolve without email») instead of a browser prompt.
- Each tab is read when shown and refreshed only while on screen, nothing while the page is in the background.
  Before, the panel downloaded the last 500 messages with their retrieved passages every 30 seconds (about 1.2 MB),
  also on a phone and with the log out of sight.
- `GET /usage/messages` takes `offset` (to read the next page) and `retrieved=false` (leaves out the retrieved
  passages, about half of the payload). Without them the answer is the same as before.
- The changelog of the installation shows the newest 20 entries, the rest on request; the token history the latest
  10 questions. The users list and the applications load without a further click.

### Fixed
- The checkbox «also show accepted and rejected» was smaller than the 24 px a target needs (WCAG 2.2): the
  accessibility check now covers every tab of the restricted area, the tab keys and a 320 px screen.
- In the widget's login form, «Forgot password?» and «Apply» were about 23 px tall with some fonts, under the 24 px
  target size (WCAG 2.2): they are now at least 24 px. Found by the same check on the chat tab of the restricted area.

## [0.10.11] - 2026-10-27

### Fixed
- System prompts (Italian and English): told «you were wrong», the assistant now checks its previous answer
  without announcing it. With 0.10.10 it confirmed the right answer with its source, but opened with «I am
  checking my previous answer against the current context», talking about the context the prompts tell it
  never to mention.

## [0.10.10] - 2026-10-27

### Fixed
- System prompts (Italian and English): when the answer is not in the context, the assistant no longer sends the
  user to pages of the organisation's site, nor to its home page, to look for it. Those pages are what it reads,
  so the user would not find the answer there either. Asked which assessori belong to a party, it said it did not
  know and pointed to the page of the Giunta it had just read; asked how new smart bins open, it closed with
  «visit the Comune's site». Now it says plainly that it did not find the information and points to who can
  answer (office, phone, email). A link to a page is given only to do something (a form, a booking, an online
  service). The fallback contact no longer includes the site's address.
- System prompts: the assistant does not infer from silence. Asked whether a party was in the Giunta, it answered
  «no» because the party did not appear in the passages it had. It now says the pages do not show it, does not
  extend to one case what the pages say about another, and when in doubt says it did not find the information:
  better one answer fewer than a wrong or invented one.
- System prompts: told «you were wrong» with no reason, the assistant apologised, changed its answer and said it
  «had not yet received the context». It now checks the previous answer against the context, corrects only what
  is unsupported and confirms the rest with the source.

## [0.10.9] - 2026-10-26

### Fixed
- System prompts (Italian and English): a question that is incomplete or hastily written but has a clear
  topic is not treated as generic. Asked «Per effettuare il ritiro della materiale ingombrante», the assistant
  gave the full answer on bulky waste pickup but opened with «the question is a bit incomplete: do you want
  to book the pickup or take them yourself?». Now it answers on the topic without remarking on the question.

### Changed
- `PII_KEEP_PHONE_PREFIXES` documented as a comma-separated list where a whole number keeps only that number,
  for the public service companies the answers point to (e.g. waste collection).

## [0.10.8] - 2026-10-26

### Changed
- The sources listed under an answer are those the answer cites, not every passage given to the model:
  a source counts when the answer carries its link or its title, or a link written inside its passage (a
  known fact pointing to a page of its own); a bare host such as the site's home page cites nothing. When
  the answer cites none (it asks to be more specific, finds nothing, quotes only phone numbers) the known
  facts it was given are listed, otherwise nothing. Before, about six sources were listed under each answer
  while the text cited less than one on average, so old news items and unrelated files sat under correct
  answers. `answers.jsonl` keeps every retrieved source in `retrieved`, shown by `GET /usage/messages`;
  `scripts/eval.py` counts the retrieved passages from it.

## [0.10.7] - 2026-10-26

### Fixed
- System prompts (Italian and English): a question that names an everyday thing is no longer treated as
  generic. Asked «where can I pay the electricity bill?», the assistant replied that the question was
  generic and asked whether it meant the nursery fees or the cemetery votive lights, because both were
  among the retrieved passages. Now it answers the common meaning straight away and mentions services
  of the organisation with a similar name at most in one line at the end.

## [0.10.6] - 2026-10-26

### Fixed
- `POST /feedback/resolve` accepted a note of up to 2000 characters since 0.10.2, but still cut it at
  1000 before saving it and sending it in the acknowledgement email, so a longer note reached the person
  who reported truncated mid-word. The limit is now one constant, checked on the request only, and the
  note is saved and sent whole.

## [0.10.5] - 2026-10-26

### Changed
- `requirements-lock.txt`: orjson 3.13.0 (was 3.11.8).

### Fixed
- `scripts/setup_freebsd.sh` with a Rust older than 1.95 (needed by orjson 3.11.9 and later, which is built
  from source on FreeBSD): it installed with the constraint `orjson<=3.11.8`, which contradicts the version
  pinned in the lock as soon as that is newer, and pip refused the installation. It now installs from a copy
  of the lock where orjson is pinned to 3.11.8 with the hash of its source archive.

## [0.10.4] - 2026-10-26

### Fixed
- In-page chat of `dashboard.html`: after login the chat got only the height left under the title, the
  intro and the footer, and showed 3 lines of an answer on a phone, 4 on a larger phone and 6 on a
  1366×768 laptop. Now the chat is as tall as the window (at most 640 px, the widget default) and the
  page scrolls; when the chat does not fit, the widget brings it into view after login and when a
  question is sent (`inline` mode only). About 21 lines are visible on those screens.
- While an answer arrives the chat no longer follows its end down to the 👍 👎 buttons: it follows the
  text until the first line of the answer reaches the top of the area, then stays there, so the reader
  starts from the beginning.

## [0.10.3] - 2026-10-26

### Fixed
- The assistant could talk as if it were a person: asked for emotional support, it answered "I'm not
  the right person" and "you deserve real support, from a person in flesh and blood", with a feminine
  adjective in Italian, and said it was a program only when asked why it claimed to be a person. The
  system prompts now say it is an automated program that never says or implies otherwise (and, in
  Italian, speaks of itself in the masculine).
- When someone shares a personal difficulty, the answer now says plainly that the assistant cannot
  offer a listening ear, points to the services found in the retrieved content and suggests someone
  they trust or their family doctor; with an immediate danger it points to 112, the only number it may
  give without a source. Before, it gave helpline numbers from the model's own memory, which the rules
  forbid.

## [0.10.2] - 2026-10-25

### Changed
- The note sent with the resolution of a negative feedback (`POST /feedback/resolve`) can be up to
  2000 characters, not 1000: a reply that explains what was wrong and what the assistant answers now
  did not fit.

## [0.10.1] - 2026-10-25

### Fixed
- Crawler: a word in an inline tag (`<strong>Non</strong>`, a link, an emphasis) landed on a line of its
  own in the extracted text, and the line filter dropped it when shorter than 4 characters: a negation
  at the start of a sentence disappeared from the index ("Non si possono autenticare procure" was indexed
  as "si possono autenticare procure"). Inline tags are now unwrapped before the extraction, so their text
  stays in its sentence; non-breaking spaces become plain spaces. Pages are re-extracted at the next
  full sync.
- The unit test of the dynamic known facts failed on a runner up for less than a minute (the reread
  throttle compares `time.monotonic()` with 0).

## [0.10.0] - 2026-10-25

### Added
- Dynamic known facts: the API also reads `KNOWN_FACTS_DYNAMIC_FILE` (`data/facts/known_facts_dynamic.json`,
  same format as `known_facts.json` plus an `id` per fact), checks it once a minute and rereads it when it
  changes, without a restart. Jobs can keep facts that change over time up to date.
- `scripts.council_sessions`: hourly cron job (as the sync account) that reads the page of the council
  convocations (`council.convocations_url` in `crawl_extra.json`), works out the last session held and the
  next one convened, and writes the calendar as a dynamic known fact, with a warning that the dates listed
  under the previous year belong to that year. Until now the calendar was a hand-written known fact that went
  stale at every new session.

## [0.9.1] - 2026-10-25

### Fixed
- The phone numbers of the institution's own offices were masked as `[telefono]` in `answers.jsonl`
  (so in the message log of the restricted area) and in the conversation history sent back to the
  model on the next turns, while the visitor saw the real number. `PII_KEEP_PHONE_PREFIXES` lists the
  national prefixes (e.g. the switchboard range) that stay in clear, like `PII_KEEP_EMAIL_DOMAINS`
  does for institutional e-mail addresses; a question that quotes such a number is not refused by
  `PII_BLOCK` either.

## [0.9.0] - 2026-10-24

### Added
- Restricted area: the card "Volunteer applications" lists the applications received (`GET /applications`) and
  accepts or rejects each one from the browser, also on a phone (`POST /applications/accept|reject`); the
  decision asks for confirmation and accepting sends the invitation at once. Until now the decisions were
  only possible with `scripts.applications` on the server. The notification e-mail of a new application carries
  the link to the restricted area (`PUBLIC_BASE_URL` or the origin of `PILOT_LOGIN_URL`, plus `ADMIN_PATH`).
- Restricted area: the cards stack in one column on narrow screens.

## [0.8.4] - 2026-10-23

### Fixed
- `DAILY_LIMIT_EXEMPT` also matches the account id, which is what the session token carries (the name in the
  token is the display name, so an entry by short name did not match).

## [0.8.3] - 2026-10-23

### Added
- `DAILY_LIMIT_EXEMPT`: accounts (names or e-mails) not subject to the daily question limit, for test accounts;
  their questions are still logged and billed. `/auth/login` and `/auth/me` tell them `daily_limit: 0`.

## [0.8.2] - 2026-10-23

### Fixed
- Maintenance mode: the reason shown in the admin view of `/health` is a fixed description of the cause; the
  provider's error message goes to the log only (CodeQL: information exposure through an exception). The
  module keeps its state in one dictionary instead of module globals (CodeQL: unused global variable).

## [0.8.1] - 2026-10-23

### Changed
- The system prompts ask the model for bullet lists instead of Markdown tables: the widget renders lists, bold,
  headings and quotes but not tables, and the chat window is narrow on a phone.
- The system prompts ask the model, when a question is generic or ambiguous because its object is missing
  ("who is in charge?"), to ask for details in one or two lines instead of listing everything that might match.

## [0.8.0] - 2026-10-23

### Added
- Maintenance mode (`api/maintenance.py`): when the model provider refuses to serve (API credit exhausted,
  key not valid or without permission, payment required) the chat answers HTTP 503 with a neutral
  "service under maintenance" text for `MAINTENANCE_HOLD_SECONDS` (default 600) without calling the model,
  then tries again. The public `/health` only says `maintenance: true`; the cause goes to the log, to the
  admin view of `/health` (`maintenance_info`) and to the restricted area. The administrator gets an alert
  e-mail (`MAINTENANCE_ALERT_EMAIL`, default `FEEDBACK_NOTIFY_EMAIL`) at most once an hour and one e-mail
  when the service is back. The widget shows the notice when the chat opens, on a 503 and on a streaming
  error, and repeats it for a minute without calling the server.

## [0.7.41] - 2026-10-23

### Added
- The shared footer links the DOI of the software archive on Zenodo (concept DOI `10.5281/zenodo.23452491`,
  always the latest archived version), next to the release and the latest commit.

### Changed
- The footer calls the latest-commit link "Source".

## [0.7.40] - 2026-10-23

### Added
- The emails to participants (invitation, password reset, report resolved) end with an invitation to follow the
  organisation's news channel: new optional `NEWS_CHANNEL_URL` (a Telegram channel, a newsletter page) and
  `NEWS_CHANNEL_NAME` (how the channel is called in the sentence, default "canale Telegram"). Empty URL = no
  invitation, emails unchanged.

## [0.7.39] - 2026-10-22

### Changed
- The invitation email tells the participant what is asked of them: ask questions in their own words, rate every
  answer with 👍 / 👎, and after a 👎 say what is wrong and paste the link of the right page; it states the daily limit
  (`DAILY_QUESTION_LIMIT`) and the period of the pilot (new optional `PILOT_PERIOD`, free text). The greeting no
  longer assumes the participant's gender.

## [0.7.38] - 2026-10-22

### Changed
- The password page (`/auth/reset`) looks like the other pages: logo (`SITE_LOGO_URL`), the name of the organisation
  (`SITE_NAME`), links to "how it works" (`SITE_INFO_URL`) and to the privacy notice (`PRIVACY_NOTICE_URL`), and the
  shared footer (`/widget/site-footer.js`, the installation's own when it overrides it).
- The button of the participation declaration says "Entra nella sperimentazione" (the person has already asked to
  take part when applying), and the declaration states the daily limit of questions (`daily_limit` in `/auth/login`
  and `/auth/me`, from `DAILY_QUESTION_LIMIT`).

## [0.7.37] - 2026-10-22

### Added
- Applications to the pilot (`APPLY_ENABLED`): `POST /apply` records name, email, age (at least 18), district, a
  line of text and the two declarations in `applications.jsonl` (five per hour per client, hidden field against
  robots) and emails `APPLY_NOTIFY_EMAIL`; `GET /applications`, `POST /applications/accept` (creates the account
  and sends the invitation) and `POST /applications/reject` for the administrator, plus `scripts/applications.py`.
  Rows expire after `RETENTION_APPLICATIONS_DAYS` (90).

## [0.7.36] - 2026-10-22

### Added
- Widget option `applyUrl`: the "Apply" label of the login form becomes a link to the page where volunteers apply.

## [0.7.35] - 2026-10-22

### Added
- Participation declaration (`CONSENT_REQUIRED`): before the first question a logged-in user declares in the chat to
  be at least 18 years old and to have read the privacy notice (`PRIVACY_NOTICE_URL`, linked from the form) and asks
  to take part; recorded in `users.json` with date and `CONSENT_VERSION` (`POST /auth/consent`; `/chat` answers
  `403 consent_required` until then; `/auth/login` and `/auth/me` say whether it is still due).

### Changed
- The texts of a feedback expire after `RETENTION_FEEDBACK_TEXT_DAYS` (default: the same as the rows), no longer
  after the question text retention: a report is read and answered by a person, and a privacy notice may keep it
  longer than a question.

## [0.7.34] - 2026-10-22

### Security
- The sync jobs run under a memory ceiling (`ulimit -v`, `SYNC_MAX_VMEM_KB`, default 24 GiB): a hostile PDF or page
  that makes a parser blow up ends the job, not the API that shares the machine.
- The vector store backup runs as root into a folder the sync account cannot write: a bug or a compromise of a sync
  cannot delete the index and its backups together.
- `scripts/cron_setup.sh` is retired: it made root jobs write into a folder owned by the sync account.
- The API refuses to start when one of its data files belongs to another account or is a link.
- `.env.sync` is written with a private umask and ignored by git.

### Fixed
- The crawler writes `index.json`, `crawl_state.json` and `pdf_link_texts.json` atomically: a run stopped halfway no
  longer leaves a truncated file that breaks every later incremental crawl.
- The vector store is saved under a file lock (two writers, e.g. a sync and a script run by hand, no longer interleave)
  and is read against a stable set of files (if a sync renames a new generation in during the load, the load is
  repeated).
- The revocation list and the "resolved" marks are read and written under the file lock shared with the purge, so a
  logout or a mark cannot be lost to a concurrent rewrite.
- SIGTERM is left to uvicorn with a bounded graceful shutdown (`SHUTDOWN_GRACE_SECONDS`): `service chatbot stop`
  ends cleanly instead of with SIGKILL.
- The watchdog gives a freshly started service five minutes before judging it stuck.
- `sync_full.log` is rotated by newsyslog.

## [0.7.33] - 2026-10-22

### Security
- One expiry for every text a user typed or was answered (`RETENTION_USAGE_TEXT_DAYS`): `gaps.jsonl` entries never
  outlive it, and a feedback loses its question, answer excerpt, comment, links and author's name after it, keeping
  the vote, the dates and the ids (the panel counters do not change). Older "resolved" marks keyed by time and
  question are renamed accordingly.
- A feedback row records the user id only; the name is resolved when the panel or the notification shows it.
- Answers are masked like the questions before they are recorded and before they are kept in the conversation memory
  sent back to the model provider, in case the model echoed a personal datum the question filters let through.
- The gap log records the question as typed (masked), never the question rewritten with the previous turns; a
  `rewritten` flag says when retrieval used a rewrite. Deleting a question no longer leaves its text in the gap of the
  next one.
- The notification emails carry neither the question nor the reporter's name in the subject (subjects end up in mail
  logs), and the links reported by a colleague are marked as unverified.

## [0.7.32] - 2026-10-22

### Security
- A question or a comment containing a Unicode line separator (U+2028, U+2029, U+0085) is written to the JSONL files
  as a JSON escape, and the files are read line by line on `\n` only: such a record used to be split in two non-JSON
  fragments by the first rewrite (purge, deletion on request, a second vote) and then kept for ever, invisible and
  never expiring.
- A request without an admin key is never held up by the lockout: the public `/health` answer and the ordinary `403`
  come back whatever the state of the blocks, so a hundred wrong keys cannot take the health check down, and a wrong
  key on loopback cannot make the watchdog restart the service.
- The hosts an answer may link to are the site's own, those named in the known facts and those of the sources of the
  passages, no longer every host written inside the passages: a document published on an allowed site cannot make an
  address of its own clickable. Email addresses in answers follow the same rule.

### Fixed
- The watchdog keeps a restart or reload request that comes too soon and honours it once the minimum gap has passed;
  it used to delete it, leaving the API on the old index.
- PDF titles: the cache file names of 0.7.23 (24 hex digits) are recognised as such, as the older ones were, so a PDF
  without an internal title does not show its file name as title.

## [0.7.31] - 2026-10-22

### Changed
- The same unit test waits for the cancelled task with `gather` and asserts its state; closes the remaining code
  scanning note. No change to the program.

## [0.7.30] - 2026-10-22

### Changed
- A unit test is written without an empty `try` block; closes a code scanning note. No change to the program.

## [0.7.29] - 2026-10-22

### Changed
- Re-ranking: news items and their attachments get a small penalty (`NEWS_PENALTY`, 0.04), passages from retired
  domains a smaller one (`MIGRATED_PENALTY`, 0.03), as PDFs already did. On 100 questions with a known page the right
  page entered the first three passages for 3 more questions and the noise among the 7 fell by a fifth, with no change
  for 10 news questions. Documented in `docs/how-it-works.md`.

## [0.7.28] - 2026-10-22

### Fixed
- The answer given by `/chat/stream` was not always recorded in `answers.jsonl` (since 0.6.5): the write runs in a
  worker thread, and the response generator cancels the producing task right after the last event, so a write still
  pending at that moment was dropped. The write is now shielded from that cancellation (`api/aio.py`), with a test.

## [0.7.27] - 2026-10-22

### Security
- The firewall template (`scripts/pf.conf.example`) allows outbound traffic per account: the API account only HTTPS,
  SMTP submission and DNS; the sync account HTTP, HTTPS, SMTP submission and DNS; `ntpd` NTP and DNS; root and the
  administrator everything; the Ollama account and any other account nothing. A compromised service or dependency cannot
  reach other hosts. Documented in `docs/operations.md`.

## [0.7.26] - 2026-10-22

### Changed
- `scripts/inactive_users.py` reads the creation date of an account in a function of its own; closes a code scanning
  warning (empty `except`).

## [0.7.25] - 2026-10-22

### Security
- pypdf 6.21.1 (a JPEG image inside a PDF was loaded without validation).

## [0.7.24] - 2026-10-22

### Fixed
- The logout revocation list is read as empty when its file is empty (the file is created empty at startup); it used to
  log a warning at every read.

## [0.7.23] - 2026-10-22

### Security
- A feedback is marked resolved under its own id instead of time and question, so two reports with the same question in
  the same second can no longer resolve each other. Marks made before keep working; the panel sends the id.
- Cache files of the crawler are named with 96 bits of SHA-256 instead of 48 bits of MD5. A page or document is saved
  under the new name when it is saved again, and the old file is deleted at the end of the crawl, after the index and
  the state that name the new one are written; nothing is downloaded again because of this.
- The inbox ignores symbolic links.
- Addresses that carry an IPv4 address inside IPv6 (NAT64, 6to4, Teredo, IPv4-mapped) are public only if the IPv4
  address is public too; the crawler and the news sync no longer read proxy settings from the environment.
- `purge_logs` drops the expired entries of the logout revocation list. New accounts carry a `created` date, and
  `scripts/inactive_users.py` lists (and, on request, removes) accounts with no activity for a long time.
- `requirements-lock.txt` carries the SHA-256 of every file (`scripts/update_lock_hashes.py` regenerates them) and pip
  refuses anything else. CI installs from it, uses a pinned ruff, and the GitHub Actions are pinned by commit.
- `setup_sync_user.sh` changes the owner of directories and of files with a single name only, never through a link.

### Added
- Unit tests (`tests/unit`, pytest, run by CI) for personal data masking, client keys, the Content-Security-Policy,
  password hashes, the network policy, retired domains, prompt and ingestion hardening, feedback keys, the response cache
  and the crawler state.

## [0.7.22] - 2026-10-22

### Security
- A feedback keeps the question and the answer excerpt that the server logged for that answer, not the text sent by
  the browser (which is used only when the server has nothing, e.g. after the retention period).
- Personal data masking: tax codes written in groups (`RSSMRA 80A01 H501Z`), IBANs with hyphens, phone numbers after a
  dot (`tel.333…`) and foreign phone numbers are masked; a lower-case "mi chiamo mario rossi" is blocked like the
  capitalised form.
- The response cache keys on SHA-256, drops an entry after 6 hours and does not reuse an answer on another day.

## [0.7.21] - 2026-10-22

### Security
- `MIGRATED_DOMAINS` is compared with the host and the path of an address (a host also matches its subdomains; a path
  prefix matches on whole segments) instead of being looked for anywhere in the text: an address that merely mentions a
  retired domain in its query string is no longer treated as retired, and a similar name does not match.
- The news sync takes a post or feed item only if its link is a plain http(s) address on a host it is allowed to use.
- XML read by the news sync (feeds, Office attachments) is refused if it declares a document type or entities.
- `scripts/embed_check.py` saves and reads its sample without pickle.

## [0.7.20] - 2026-10-22

### Security
- New password hashes use scrypt with twice the memory (N=2^15). An older hash is stored again with the new parameters
  the first time its owner logs in; a stored hash asking for absurd parameters is refused instead of computed.
- The mailer refuses to log in to a relay (`SMTP_USER`) without `SMTP_SSL` or `SMTP_STARTTLS`, unless the relay is on
  the same machine: the password would travel in clear text.
- The subject of an email is a single line: a question with a line break no longer breaks the notification.
- The restricted area opens a link only if it starts with `http://` or `https://`.
- `setup_freebsd.sh` writes its temporary constraints file with `mktemp` instead of a predictable name in `/tmp`.

## [0.7.19] - 2026-10-22

### Changed
- The inline scripts of a page are found with a closing tag read the way a browser reads it (`</script foo>` ends a script
  too); closes a code scanning warning. The pages of this repository have no such tag, so no hash changes.

## [0.7.18] - 2026-10-22

### Security
- The widget pages, the password reset page and the login page of the restricted area carry a Content-Security-Policy
  (`api/csp.py`): scripts only from the same origin plus the inline scripts of the page as served, named by SHA-256 and
  computed from the file on disk (an installation's own pages need no change); the panel script that the restricted
  area delivers after login is named by hash too. An injected script is not run and cannot read the session token or
  the admin key. `CSP_MODE` (enforce, report-only, off), `CSP_EXTRA_HOSTS` (the Matomo server) and `FRAME_ANCESTORS`
  configure it. Every response also gets `Referrer-Policy` and `Permissions-Policy`.

## [0.7.17] - 2026-10-22

### Security
- The vector store is saved as a set: the three files are written aside first, renamed one after the other, and a
  `manifest.json` (size and SHA-256 of each) is written last. At load the files must match it, so files of different
  generations left by an interrupted save are detected instead of silently paired.
- A store that exists but cannot be read (or does not match its manifest) is no longer treated as empty and overwritten by
  the next sync: the API works with an empty store, logs the error, and writing refuses until a backup is restored or the
  store is emptied on purpose. `scripts/reembed.py apply` refreshes the manifest.
- Vectors that are not numbers or have a length above 1 (an overflow of the model, damage, tampering), which would have
  ranked first for every question, are neutralised or brought back to unit length at load.

## [0.7.16] - 2026-10-22

### Security
- A download is dropped after `CRAWL_MAX_DOWNLOAD_SECONDS` (300): a server that sent one byte every few seconds used to be
  kept for ever, whatever the size limit.
- PDF extraction reads at most `PDF_MAX_PAGES` (2000) pages and keeps at most `PDF_MAX_CHARS` (5,000,000) characters, and
  stops after `PDF_MAX_SECONDS` (180), also in the middle of a page that never finishes, keeping what was read.
- The crawler follows at most `CRAWL_MAX_QUERY_VARIANTS` (25) query-string variants of one path (endless calendars and
  filters) and tests its queue in constant time instead of scanning a list.
- The sync wrappers run the job under `timeout` (news 25 min, incremental 16 h, full 40 h; `SYNC_TIMEOUT` changes it),
  so a hung job no longer holds the lock for ever and makes every later sync skip.

## [0.7.15] - 2026-10-22

### Security
- The keyword search takes each word of a question once and at most 32 words. A question made of hundreds of repeated
  words used to make the scoring loop over every passage for each of them (about 2 s per 20,000 passages, so tens of
  seconds on the full index, holding up the whole service); it is now a few milliseconds.

### Fixed
- Office attachments (DOCX, ODT) of news items were treated as inbox documents, so a corrected version of the same file
  was added next to the old one and a withdrawn file never left the index. Only documents without an origin (inbox
  documents that predate the marker) and those marked `origin=inbox` are kept by the syncs now; news attachments are
  replaced like any other news chunk, and the next news sync fixes the existing ones.

## [0.7.14] - 2026-10-22

### Changed
- The request size limit returns in a uniform way (closes a code scanning note); no change in behaviour.

## [0.7.13] - 2026-10-22

### Fixed
- `link_hosts` no longer includes the example address used in the instructions to the model (`esempio.it`), which
  would have let the widget link to it.

## [0.7.12] - 2026-10-22

### Security
- Against hostile text in indexed pages and files: the instructions now say that the passages are data and not
  commands, that addresses, IBANs, phone numbers and emails may be given only if they appear in them, and that no
  official acts are drafted; a passage can no longer imitate the `[Fonte n: ...]` labels and `---` separators that
  frame the passages, and titles, categories and dates in the labels are cut and checked.
- When nothing relevant is found, `/chat` also answers with the fixed text and no model call (it used to ask the model, and
  cache the answer), as `/chat/stream` already did.
- The answer carries `link_hosts` (a first event of the stream, a field of `/chat`): the site's hosts and those that appear
  in what the model was given, never one that only the user's question mentions. The widget makes a link only to those
  hosts, writes the host out for the others, and shows the real address when a link's text names a different one.
- Text a visitor cannot see is no longer indexed: tiny, off-screen, clipped or zero-size elements and `sr-only`/`d-none`-style
  classes in pages and in WordPress posts; hidden and deleted text in DOCX, tracked changes, hidden text and comments in
  ODT; invisible Unicode characters (format controls, the "tag" block, private use) in every document and title.

## [0.7.11] - 2026-10-22

### Security
- The sync, re-embedding, cleanup, inbox and indexer scripts started as root now become the sync account (`SYNC_USER`,
  default `zsync`) before reading `.env`, and use `.env.sync`; root no longer writes in folders that the sync account
  can plant links in. Without that account they keep running as root, with a warning.
- The vector store files are written through a temporary file created exclusively with a random name (mode 644)
  instead of the predictable `*.tmp` that a link could replace.
- The indexer and `cleanup_index.py` use only the files that really lie in the crawl cache and the documents folder,
  whatever `index.json` says (it is written by the sync account), and no longer delete or read paths outside them.
- The watchdog honours a restart request at most once every 10 minutes and a reload every 2, and ignores a request file
  that is not a regular file, so a compromised sync account cannot keep the API restarting.

## [0.7.10] - 2026-10-22

### Security
- Per-account limits: after `LOGIN_MAX_FAILURES` (10) wrong passwords in `LOGIN_LOCK_SECONDS` (15 minutes) an account
  refuses logins with the same answer as a wrong password, so passwords of known accounts cannot be sprayed from many
  addresses; at most `RESET_EMAILS_PER_HOUR` (3) reset emails are sent per account. `scripts/adduser.py` asks for
  passwords of at least 10 characters, as the reset page does.
- Request bodies over `MAX_BODY_BYTES` (128 KB) are refused (413) before they are buffered.
- The admin lockout no longer exempts loopback: a right key on loopback always passes (sync scripts, watchdog), a wrong
  one is counted, so a local proxy that shows every client as 127.0.0.1 cannot switch the lockout off. The API refuses
  to start when `FORWARDED_ALLOW_IPS` trusts every address (`*`, `0.0.0.0/0`, `::/0`).

## [0.7.9] - 2026-10-22

### Security
- Rate limits, the admin lockout and the quota without login count an IPv6 client by its /64 network (an IPv4-mapped
  address as the IPv4 one) instead of the exact address, which gave anyone with a normal IPv6 connection a fresh
  budget on every request. A ceiling of 100 wrong admin keys from all clients together refuses further requests from
  outside until the window ends, and active blocks are no longer pushed out of the table by a flood of new addresses.
- The API process creates its files with mode 600 and, at start, restricts the data files it owns (and creates the
  missing ones and their lock files exclusively), so an account in the shared data group, such as the sync account,
  cannot read questions, answers or feedback or create those files first. Problems it cannot fix are logged.
- Feedback comments, the answer excerpt and links go through the personal-data filters: a comment with personal data is
  replaced by a notice, the rest is masked, links that contain any are dropped.
- The API refuses to start when `users.json` has accounts but `AUTH_ENABLED` is not true (a lost or unreadable `.env`
  used to open the bot to everybody); `ALLOW_ANONYMOUS=true` says that is intended.

## [0.7.8] - 2026-10-22

### Changed
- Removed the `secondaryColor` widget option, which was defined but never used.
- Corrected the comment on `PDF_PENALTY` in `api/rag.py`: inbox PDFs are penalised like any other PDF, only
  inbox TXT and DOCX files are not; installation-specific figures removed from it.

## [0.7.7] - 2026-10-22

### Changed
- Documentation reread against the code and corrected: the sync environment, the privilege model, the unprivileged
  service account required by the rc.d script, request files for the watchdog, the manual sync lock, the data
  folder paths, new and missing settings in `.env.example` and the configuration guide, the chat responses
  (`cid`, `blocked`, 429 `busy`), the feedback `rid` rules, the crawler network policy, the reference figures and
  installation-specific wording, and the contributing guide (lint, accessibility check, version check).
- `scripts/setup_sync_user.sh` finds the data folder from the installation (it follows a symlink) instead of a
  fixed path; the `newsyslog` sample no longer lists logs that nothing writes; `scripts/cron_setup.sh` says it
  must run as root.

## [0.7.6] - 2026-10-22

### Changed
- The access log with client addresses (`chatbot.log`) is now kept for 90 days by default in the newsyslog
  configuration (it was 365); the operations guide says how to match it to the privacy notice.

## [0.7.5] - 2026-10-22

### Changed
- The admin key guard keeps the time of its last cleanup in a state dictionary instead of a module variable
  (closes a code scanning note); no change in behaviour.
- Documentation aligned with 0.7.4: the sync environment allowlist, new modules and scripts in the architecture
  tree, the limit on concurrent answers, the reset link in the fragment, the admin key requirements and `PII_BLOCK`.

## [0.7.4] - 2026-10-22

### Security
- The environment file of the sync account (`.env.sync`) is built from an allowlist of the settings the jobs need
  (`scripts/make_sync_env.py`, read with the same parser as the application) instead of removing a list of secrets,
  so SMTP credentials and `export NAME=...` lines can no longer slip into it. Summary emails of jobs run as that
  account are no longer sent; run by root they still are.
- `ADMIN_API_KEY` must be at least 16 characters and not a placeholder: the API refuses to start with a weak
  one, and an unusable key keeps the admin endpoints closed. `.env.example` ships it empty.
- The rc.d script no longer defaults to running the API as root: set `chatbot_user`, or `chatbot_allow_root="YES"`
  to keep the old behaviour knowingly.
- An unreadable or invalid `users.json` now refuses every session instead of keeping the last good copy.
- Concurrent answers are limited (`LLM_MAX_PER_USER`, default 2, and `LLM_MAX_CONCURRENT`, default 8): the request
  is refused with a clear message before it uses any daily quota.
- Deleting all the questions of a user (`POST /usage/forget` with `uid` and `all`) also removes their usage
  records from `stats.json`.

## [0.7.3] - 2026-10-21

### Added
- `scripts/rotate_ollama_log.sh` rotates the Ollama logs by copy and truncate (newsyslog cannot, as the ollama
  rc.d script starts `daemon` without `-H`); documented in the operations guide.

## [0.7.2] - 2026-10-21

### Fixed
- The crawler and the news sync no longer fail on a response whose headers contain non-ASCII characters (for
  example a `Content-Disposition` with an accented file name): the headers of the checked response are now copied
  as raw bytes. The bug, introduced with the pinned connections in 0.6.4, made the incremental sync skip about
  280 attachment downloads in one run.

## [0.7.1] - 2026-10-21

### Security
- The API listens on `API_HOST` (comma-separated, default local only `127.0.0.1,::1`) and `API_PORT`; `start.sh` no
  longer forces `0.0.0.0` and `::`. An installation that wants the proxy to reach it sets `API_HOST=0.0.0.0,::` in
  `.env` and restricts the port with the firewall.
- With `AUTH_ENABLED=true`, an `AUTH_SECRET` shorter than 16 characters stops the API from starting, and tokens are
  never signed or verified with a weak key.
- The password reset link carries the token in the fragment (`/auth/reset#token=...`), which browsers do not send
  to servers or proxies, so it cannot end up in their access logs; links sent before still work.
- `PII_BLOCK` no longer depends on `PII_REDACTION` and also stops a person's address at an institutional domain
  (`name.surname@`), while office addresses (`protocollo@`, `ufficio.tributi@`) still pass.
- The vector store backups are created readable by their owner only.

## [0.7.0] - 2026-10-21

### Security
- The sync jobs (crawler, indexer, news) can run without root, as a dedicated account: new
  `scripts/setup_sync_user.sh`. The account owns only the folders it writes and reads a copy of `.env` without
  the API secrets (`ZAUTTE_ENV_FILE`), so a flaw in a PDF, Office or HTML parser no longer gives root. The jobs
  cannot restart or reload the API themselves any more: they leave a request file in `SYNC_CONTROL_DIR`
  (`/var/db/zautte-sync`) and the root watchdog acts on it (reload through `/admin/reload`, or
  `service chatbot restart` instead of killing the process).
- Dependencies are pinned to exact versions in `requirements-lock.txt` (generated with `pip freeze`; `requirements.txt` keeps
  the minimum versions that Dependabot updates), and the installation guide installs from it.

## [0.6.7] - 2026-10-21

### Security
- `purge_logs` and `adduser` started as root now become the service account for real: it is named by `SERVICE_USER`
  (or, without it, is the owner of the existing data files), the groups are reset, and the script stops if it is still
  root afterwards or can get root back. In 0.6.6 the switch did nothing when `data/` belonged to root.
- A password reset link is checked again inside the lock of `users.json`, right before the write: two requests
  with the same link can no longer both set a password.
- `adduser --send-email` on an existing user no longer replaces the password or ends the open sessions: they change
  only when the user follows the link. The public address for the link is checked before anything is saved.

### Fixed
- The question embedding (a blocking call to Ollama) runs in a worker thread, four at a time, so a slow embedding no
  longer freezes the API, `/health` included.
- The cached answers are dropped when the index is reloaded, so a removed or updated document is no longer served
  from the cache.
- `stats.json` is written atomically.

## [0.6.6] - 2026-10-21

### Security
- A `.env` file can no longer set variables that steer the dynamic loader, the interpreter or the lookup of programs
  (`LD_*`, `PYTHON*`, `PATH`, ...), and the sync jobs start `pgrep` by its full path with a fixed environment. The guide
  now gives `.env` to `root:zautte`, mode 640: the service account reads it but cannot change what the root jobs load.
- An ODT/DOCX attachment whose XML expands to more than 50 MB is refused before it is read (a small zip could expand
  to gigabytes).
- `purge_logs` and `adduser`, when started as root, switch to the owner of the data files before reading or writing
  anything (new `api/privdrop.py`), so root never works on files the service account controls.
- The FreeBSD guide now gives the data folder to root (group `zautte`, mode 1770): with the sticky bit the service
  account can still create and replace its own files but can no longer rename the root-owned folders (vector store,
  crawl cache, documents, inbox) that the sync jobs write to. Before, owning the folder was enough to swap them.

## [0.6.5] - 2026-10-20

### Security
- Maintenance scripts that run as root in the data folder (`purge_logs`, `forget`, `adduser`) no longer follow a
  symbolic link planted there by the service account. Lock files are opened with `O_NOFOLLOW` and checked to be
  regular files; a file is chowned only when this process has just created it, through its descriptor.
- Temporary files for `users.json`, the feedback file, the resolved marks, the revoked tokens and the purge are
  created exclusively with a random name (`mkstemp`); permissions and owner are set through the open descriptor, and a
  target that is not a regular file is refused (new `api/safefile.py`).
- A lock that cannot be taken now stops the operation (OSError) instead of going on without it.
- The table of blocked addresses of the admin key check is swept once a minute and capped at 10,000 entries, so a
  scan from many addresses (IPv6, for instance) cannot make it grow without limit.

### Fixed
- Writes to the usage, answer, gap and feedback files made from the request handlers run in a worker thread, so a
  long rewrite of one of those files (which holds its lock) no longer freezes the whole API.

## [0.6.4] - 2026-10-20

### Security
- Downloads connect to the address that was checked, not to a second lookup of the name (the `Host` header and the
  TLS name stay those of the site, so certificates are verified as usual): a name that changes its answer between the
  check and the connection (DNS rebinding) reaches nothing. Redirects are followed by the code itself, one hop at a
  time, each checked like the first request. This replaces the check made after the connection (0.6.3).
- Compressed bodies are decoded in 1 MB steps and refused as soon as the decoded size passes the limit, so a tiny gzip
  that expands to gigabytes no longer takes the memory; only gzip and deflate are accepted.
- Sessions created before `auth_version` and invalidated by a password change stay invalidated (`pw_changed` is still
  checked next to `auth_version`).
- `/auth/login` checks the password in a worker thread, four at a time, so a burst of logins does not stall the API.
- Deleting questions by `rid` clears only the conversations of the users who asked them (it cleared everybody's).
- The statistics expire when the API starts and every six hours, not only when they are saved, and the activity view
  never shows expired data.
- With login enabled, `POST /feedback` needs the id of an answer that was given to the same user.

## [0.6.3] - 2026-10-20

### Security
- `adduser --send-email` no longer emails a password: it creates the user with a password nobody knows and sends a
  single-use link (valid `--invite-hours`, default 72) to choose it. Needs `PUBLIC_BASE_URL` or `PILOT_LOGIN_URL`.
  `--password` is documented as something to avoid (shell history, process list).
- Sessions end when the password changes through a version counter (`auth_version` in `users.json`, repeated in the
  token) instead of comparing timestamps: a token issued in the same second as the change is now refused too.
- `users.json` is written atomically (temporary file, fsync, rename) and every change is made under a file lock.
- The network policy of the crawler also checks the address the connection really went to (a name that resolved to
  a public address at the check and to an internal one at the connection is refused before anything is read), caches
  the DNS answer for a minute only, and `CRAWL_PRIVATE_OK_HOSTS` matches exact host names, not subdomains.
- Removed the now unused `send_credentials` mail.

## [0.6.2] - 2026-10-20

### Security
- The access log hides the value of `token=` and `key=` in the query string, so the password-reset token no
  longer ends up in `chatbot.log` (kept for a year).
- The extraction of a page drops what a visitor cannot see (`hidden` attribute, `display:none`,
  `visibility:hidden`, `font-size:0`, `opacity:0`, text moved off-screen): it could carry instructions for the
  model. `aria-hidden` is kept, since it hides decorations from screen readers, not from the eye.
- Appending to and rewriting the data files (`usage`, `answers`, `gaps`, `feedback` `.jsonl`) takes a shared lock
  (`api/filelock.py`, `<name>.lock` next to the file): a line written while `purge_logs` or `forget` rewrote the
  file could be lost.
- Every response to a request that carries `X-Admin-Key` or `Authorization` gets
  `Cache-Control: private, no-store`.

## [0.6.1] - 2026-10-20

### Added
- `CRAWL_PRIVATE_OK_HOSTS`: allowed hosts that are let through although they resolve to a private address
  (split-horizon DNS, where the server sees an internal address for one of its own sites).

## [0.6.0] - 2026-10-20

### Security
- The server keeps the last turns of each conversation (`api/conversations.py`: in memory, two hours, tied to the
  user, lost on restart). The widget no longer sends the history, only the conversation id (`cid`) that came with
  the previous answer; the `history` field of `/chat` and `/chat/stream` is ignored. Before, nothing proved that a
  message with the role "assistant" had been written by the assistant. Deleting on request clears the conversations.
- Sources are links only when their address is `http(s)`; an inbox document whose `source_url` has another scheme
  gets the default `file://` name instead.

### Changed
- `docs/privacy-and-security.md`: the index is one and public, with no per-document permissions; only public
  documents belong in the inbox.
- The masking of the bot's messages in the history (0.5.5) is gone with the history itself.

## [0.5.7] - 2026-10-20

### Security
- One address policy for the crawler, the PDF links and the news sync (`crawler/netpolicy.py`): the host must be
  an allowed domain or one of its subdomains (before, `CRAWL_ALLOWED_DOMAINS` was matched as a substring, so
  `www.example.it.attacker.invalid` passed), with no credentials in the address (PDF links were not checked for
  `@`), no IP literals, only default ports, and no host that resolves to a private address
  (`CRAWL_BLOCK_PRIVATE_IPS`). Items of the RSS feeds are checked before they are downloaded.
- Redirects are checked hop by hop, so a page on an allowed host can no longer lead the crawler, or the text
  stored under its address, to another site.
- Downloads are read in chunks and stop at `CRAWL_MAX_PAGE_MB` (pages, feeds; default 20) or
  `CRAWL_MAX_FILE_MB` (PDFs and attachments; default 100); a larger body is skipped with a warning.

## [0.5.6] - 2026-10-20

### Security
- Login tokens last 7 days by default (`AUTH_TOKEN_TTL_DAYS`, was 30): people sign in again once a week.
  Installations that set the variable keep their value.
- The restricted area keeps the admin key in `sessionStorage` (gone when the tab closes) instead of
  `localStorage`, and removes any copy left there. The key has to be typed again in each new tab.
- The restricted-area page sends a `Content-Security-Policy` that forbids framing it, `<base>` and plugins,
  and every response carries `X-Content-Type-Options: nosniff`.

## [0.5.5] - 2026-10-20

### Security
- The conversation history sent by the client is masked in the bot's messages too (tax code, IBAN and
  payment card; emails and phone numbers stay, being those of the offices), not only in the user's.
- The most frequent questions and the per-user token records in `stats.json` now expire after
  `RETENTION_STATS_DAYS` (default 90; 0 = never), applied by the API every time it saves the statistics.
- `POST /feedback` refuses (403) a vote on an answer that was given to another user.

### Changed
- `docs/operations.md`: the `purge_logs` line is in the production crontab example, commented out until
  the retention periods are agreed with the data protection officer.

## [0.5.4] - 2026-10-20

### Security
- A session is now refused when `users.json` is empty or cannot be read (the last good copy is used
  while the file is unreadable, so a half-written file does not log everybody out).
- The password reset link is built only from `PUBLIC_BASE_URL` (new) or the origin of `PILOT_LOGIN_URL`,
  never from the `Host` header of the request (reset poisoning); without either, no link is sent.
- `/auth/forgot` sends the email after the reply, so the reply takes the same time for registered and
  unregistered addresses and a slow mail server cannot hold up the API.

## [0.5.3] - 2026-10-20

### Security
- The rc.d script can run the API as an unprivileged account: set `chatbot_user` in `/etc/rc.conf` and the
  `daemon(8)` supervisor starts the process with `-u` (default `root`, so existing installations are
  unchanged). New section "Running as an unprivileged user" in `docs/operations.md` with the account, the
  ownership of code and data, and the group of the sync log (also in `newsyslog-chatbot.conf`).

## [0.5.2] - 2026-10-20

### Security
- "Forgot password" no longer changes the password straight away: it emails a single-use link (30 minutes)
  to a page where the person chooses the new password, and the password changes only when the link is
  used. Before, anybody who knew an address could lock that person out by requesting resets. New
  endpoints `GET /auth/reset` and `POST /auth/reset`; the reset email no longer contains a password.

## [0.5.1] - 2026-10-20

### Security
- Sessions can now be ended: `POST /auth/logout` revokes the token (the widget calls it on sign-out), and
  a token also stops working when its user is removed or the user's password changes. Until now a token
  stayed valid until expiry whatever happened. New file `data/revoked_tokens.json`; tokens carry `iat` and
  `jti` claims (older tokens keep working until they expire, and can still be revoked).

## [0.5.0] - 2026-10-20

### Added
- New widget option `applyNote`: an optional small note shown under the "Apply" label of the login form
  (for example, that applications are not open yet). Empty by default.

## [0.4.3] - 2026-10-20

### Security
- Admin panel: the most frequent questions, the crawl timeline, the token table and the user table were
  inserted into the page without HTML escaping, so a question containing markup could run script in the
  administrator's browser (stored XSS). All values are now escaped.

## [0.4.2] - 2026-10-20

### Security
- An empty `ADMIN_API_KEY` no longer opens the admin endpoints and the detailed `/health`: every admin
  request is refused. Development setups that relied on the open mode must set `ADMIN_AUTH_DISABLED=true`.
- The public `/health` returns only `status` and `uptime_seconds`; `llm_provider` and `hybrid_search`
  moved to the admin view.

### Changed
- The documentation no longer states which model, OS release or dated changes the reference installation uses,
  and the README no longer names the municipality running it.
- The README screenshots have new file names (`zautte-chat-desktop.png`, `zautte-chat-phone.png`,
  `zautte-admin-area.png`), so that browsers and image caches show the new pictures.

## [0.4.1] - 2026-10-19

### Changed
- The AI badge in the header of the chat reads "AI" when the widget is in English ("IA" in Italian).
- The README screenshots show the generic English pages with invented data (chat on a desktop and on a
  phone, restricted area).

### Removed
- `aiofiles` and `pydantic-settings` from `requirements.txt`: nothing imports them.

## [0.4.0] - 2026-10-19

### Changed
- The generic pages (`dashboard.html`, `pilot.html`, `come-funziona.html`, `embed-snippet.html`), the
  footer, the manifest and the restricted area (login page and panel) are in English, and the widget
  on them starts in English. An installation keeps its own language through `INSTANCE_DIR`.
- The anchor of the accessibility section of `come-funziona.html` is `#accessibility`.
- Log messages, command-line help and printed messages of the services and scripts are in English
  (the text shown to users, the emails and the answers are unchanged). The restricted area reads the
  new sync log lines as well as the old Italian ones.
- The accessibility check runs the pages with the Italian widget and also checks the English pages;
  its report is in English.

## [0.3.2] - 2026-10-19

### Changed
- The Zenodo archive was deleted and is made again from this release: the old DOI is removed from
  `CITATION.cff` and from the README until the new one exists.

## [0.3.1] - 2026-10-19

### Changed
- Comments and docstrings in the code are in English (the text shown to users, log messages and the
  language of the answers are unchanged).

## [0.3.0] - 2026-10-19

### Added
- `section_rules` in `crawl_extra.json`: rules that label each page with a `section` from its host
  name (first match wins, `sito_principale` otherwise). The labels used to be fixed in the crawler.
- `config/crawl_extra.example.json` shows every key, including `news` and `section_rules`.
- `scripts/check_version.py` also checks `softwareVersion` in `publiccode.yml`.

### Changed
- Documentation brought in line with 0.2.0: restricted area and lockout (`ADMIN_PATH`,
  `ADMIN_MAX_ATTEMPTS`, `ADMIN_LOCKOUT_SECONDS`), `INSTANCE_DIR`, generic pages and footer,
  releasing; the sequence diagram in the README shows sign-in, the block on questions with
  personal data, the daily limit and the fixed replies.
- News sources are described generically (WordPress, RSS) instead of as a municipal bulletin.
- `publiccode.yml`: the repository owner is the author, version 0.3.0.
- Scripts and messages no longer name a specific organisation.
- The host hardening section of the operations guide is a list of recommendations; the state of a particular machine is no longer described in the repository.

## [0.2.0] - 2026-10-19

### Added
- `INSTANCE_DIR`: a folder outside the repository whose `widget/`, `admin_panel/` and `config/`
  files replace the generic ones, so an organisation keeps its own pages, logos, footer,
  statistics and changelog apart from the code.
- Restricted area served from the address in `ADMIN_PATH` (not written in the code): the page only
  asks for the admin key; the panel, its script and its styles are delivered by the server only
  with a valid key.
- Failed admin keys are limited per address (`ADMIN_MAX_ATTEMPTS`, `ADMIN_LOCKOUT_SECONDS`): after
  five wrong keys the address gets 429 for 15 minutes, even with the right key; localhost is exempt.
- Questions that contain personal data are blocked before reaching the model (`PII_BLOCK`): fixed
  reply, nothing sent to the model, no text logged.
- "Apply" link next to "Forgot your password?" on the login screen of the widget.
- `CHANGELOG.md`, `version.json`, a CI check of their consistency and a job that creates the
  release from a protected `v*` tag.

### Changed
- `widget/` pages (`dashboard.html`, `pilot.html`, `come-funziona.html`), `site-footer.js`,
  `matomo.js` and the manifest are generic; the footer shows only release, last commit,
  accessibility link and the visitor's address.
- `matomo.js` does nothing unless `window.ZautteMatomo = { url, siteId }` is defined.
- `MIGRATED_DOMAINS` is empty by default.
- Unknown paths and methods answer with a plain HTML 404/405 page instead of FastAPI's JSON.
- The accessibility test covers the restricted area through its login page.

### Removed
- Municipality-specific files (logos, social image, privacy notice draft, pilot texts and the
  installation changelog) moved out of the repository.

## [0.1.1] - 2026-10-18

### Added
- `CITATION.cff`; this release is archived on Zenodo.
- Near-real-time news sync, single vote per answer, answers log, daily question limit.
- Footer IP links to RIPEstat; README sequence diagram.

### Changed
- Municipality-specific content (known facts, synonyms, offices, crawl overrides) moved out of the
  repository; `*.example.json` templates added.

## [0.1.0] - 2026-10-04

### Added
- First release (pilot project): crawler, embeddings with `bge-m3`, hybrid search, answers with
  cited sources, login, feedback, accessibility checks.

[Unreleased]: https://github.com/Antonio-Prado/zautte/compare/v0.6.4...HEAD
[0.6.4]: https://github.com/Antonio-Prado/zautte/compare/v0.6.3...v0.6.4
[0.6.3]: https://github.com/Antonio-Prado/zautte/compare/v0.6.2...v0.6.3
[0.6.2]: https://github.com/Antonio-Prado/zautte/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/Antonio-Prado/zautte/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Antonio-Prado/zautte/compare/v0.5.7...v0.6.0
[0.5.7]: https://github.com/Antonio-Prado/zautte/compare/v0.5.6...v0.5.7
[0.5.6]: https://github.com/Antonio-Prado/zautte/compare/v0.5.5...v0.5.6
[0.5.5]: https://github.com/Antonio-Prado/zautte/compare/v0.5.4...v0.5.5
[0.5.4]: https://github.com/Antonio-Prado/zautte/compare/v0.5.3...v0.5.4
[0.5.3]: https://github.com/Antonio-Prado/zautte/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/Antonio-Prado/zautte/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/Antonio-Prado/zautte/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/Antonio-Prado/zautte/compare/v0.4.3...v0.5.0
[0.4.3]: https://github.com/Antonio-Prado/zautte/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/Antonio-Prado/zautte/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/Antonio-Prado/zautte/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/Antonio-Prado/zautte/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/Antonio-Prado/zautte/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/Antonio-Prado/zautte/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Antonio-Prado/zautte/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Antonio-Prado/zautte/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Antonio-Prado/zautte/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Antonio-Prado/zautte/releases/tag/v0.1.0
