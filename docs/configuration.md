<sub>[Zautte](../README.md) › [Documentation](README.md) › Configuration</sub>

# Configuration

Configuration lives in `config/settings.py`, which loads variables from `.env` via `python-dotenv` (real environment variables take precedence). Names that steer the loader, the interpreter or program lookup (`PATH`, `HOME`, `LD_*`, `DYLD_*`, `PYTHON*`, `SSL_CERT*`, `REQUESTS_CA*`, `CURL_CA*`, `BASH_*`, `MALLOC_*`, …) are ignored when found in `.env`. `ZAUTTE_ENV_FILE` (read from the environment only) points to an alternative env file; the unprivileged sync account uses it. Site-specific data lives in `config/*.json`; the retrieval thresholds and fusion weights (`MIN_SIMILARITY`, `RETRIEVAL_CONFIDENCE`, `VECTOR_WEIGHT`/`BM25_WEIGHT`, `PDF_PENALTY`, `NEWS_PENALTY`, `MIGRATED_PENALTY`) are constants in `api/rag.py`, calibrated for the embedding model in use.

## Separating your organisation's files from the code

The repository holds the generic product. Everything that belongs to one organisation (its pages, logos, footer, statistics, the changelog of the installation, the privacy notice) lives outside the repository, in a folder pointed to by `INSTANCE_DIR` in `.env`:

```
your-instance/
├── widget/        # replaces the files of the same name served at /widget/ (dashboard.html, pilot.html, come-funziona.html, site-footer.js, matomo.js, manifest.webmanifest, logos, og.png...)
├── admin_panel/   # panel.html/css/js and login.html replace the generic ones; changelog.html is appended to the panel
└── config/        # known_facts.json, synonyms.json, offices.json, crawl_extra.json (symlinked into config/)
```

A file that is missing from the folder falls back to the generic one in the repository, so you only keep what you change. The path of the restricted area is set with `ADMIN_PATH` in `.env` (empty = the area is off), so it does not appear in the code.

## `.env` File

```ini
# Site to index (required)
SITE_URL=https://www.your-site.com
SITE_NAME=Your-organization
# Domains allowed during the crawl (comma-separated; with an empty list only the start URLs are fetched)
CRAWL_ALLOWED_DOMAINS=www.your-site.com
# A host is allowed if it is one of these domains or a subdomain of one. Other hosts, IP addresses,
# hosts resolving to a private address and redirects to them are refused.
CRAWL_BLOCK_PRIVATE_IPS=true
# Hosts of yours that resolve to a private address on this server (split-horizon DNS)
CRAWL_PRIVATE_OK_HOSTS=
# Limits of one download (MB): pages and feeds / PDFs and other attachments
CRAWL_MAX_PAGE_MB=20
CRAWL_MAX_FILE_MB=100
# Longest time of one download (seconds), and distinct query-string variants of one path the crawler follows
#CRAWL_MAX_DOWNLOAD_SECONDS=300
#CRAWL_MAX_QUERY_VARIANTS=25
# PDF extraction: pages read, characters kept, seconds on one file (what was read so far is kept)
#PDF_MAX_PAGES=2000
#PDF_MAX_CHARS=5000000
#PDF_MAX_SECONDS=180
# OCR of the PDFs without usable text (scans, fonts without a Unicode map): auto = when pdftoppm and
# tesseract are installed; on = required; off = never. Pages, resolution, language, seconds per file
#PDF_OCR=auto
#PDF_OCR_MAX_PAGES=40
#PDF_OCR_DPI=200
#PDF_OCR_LANG=ita
#PDF_OCR_MAX_SECONDS=180
# PDFs read without searchable text: where the readers log them, and who gets the weekly list (default FEEDBACK_NOTIFY_EMAIL)
#PDF_QUALITY_FILE=data/crawl_cache/pdf_quality.jsonl
#PDF_QUALITY_REPORT_TO=
# Known facts with an end date or a date to check them again: who gets the list (default FEEDBACK_NOTIFY_EMAIL)
# and how many days before a date it starts
#KNOWN_FACTS_REPORT_TO=
#KNOWN_FACTS_REPORT_DAYS=7
# Where the job that reads again the pages the facts come from keeps what it read, and after how many days
# a dynamic fact no job has written is reported (0 = never)
#KNOWN_FACTS_WATCH_FILE=data/facts/known_facts_watch.json
#KNOWN_FACTS_STALE_DAYS=3
# For a page that changed, ask the model what to change in the fact: proposals a mail (each a paid request;
# 0 = none). They are printed in the mail, never applied
#KNOWN_FACTS_DRAFT_MAX=0
# Domains whose links are dead after a migration: content stays indexed, links are hidden
# (comma-separated domains or path prefixes; empty = none)
MIGRATED_DOMAINS=

# LLM provider: "ollama" (local), "claude" (Anthropic API), "bedrock" (Claude on AWS Bedrock)
# or "openai" (any service with an OpenAI-compatible API)
LLM_PROVIDER=ollama

# Ollama
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=llama3.1:8b
OLLAMA_EMBED_MODEL=bge-m3

# Claude API (see "Using a hosted model in a public administration" in docs/privacy-and-security.md)
ANTHROPIC_API_KEY=
CLAUDE_MODEL=claude-sonnet-4-6
# Reasoning effort (low|medium|high) for adaptive-reasoning models
# (Sonnet 5.x, Opus 4.7 and later); ignored by claude-sonnet-4-6
LLM_EFFORT=low
# Rewrites follow-up questions into standalone queries before retrieval
QUERY_REWRITE=true
# Model used for the rewrite (default: the answer model)
#CLAUDE_REWRITE_MODEL=
# Longest answer of Claude, in tokens (default 1024): raise it if long answers stop halfway
#CLAUDE_MAX_TOKENS=1024
#BEDROCK_REWRITE_MODEL=

# Claude on AWS Bedrock (pip install --require-hashes -r requirements-lock.txt -r requirements-bedrock-lock.txt); the "eu." inference
# profile keeps processing inside EU regions. AWS credentials come from the
# standard chain (AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY, AWS_PROFILE, ...).
BEDROCK_AWS_REGION=eu-south-1
BEDROCK_MODEL=eu.anthropic.claude-sonnet-4-6

# OpenAI-compatible API (LLM_PROVIDER=openai): POST {OPENAI_BASE_URL}/chat/completions with a bearer key
#OPENAI_BASE_URL=https://api.example.com/v1
#OPENAI_API_KEY=
#OPENAI_MODEL=
#OPENAI_REASONING_EFFORT=none

# Personal data in questions: masked before the LLM and the logs
PII_REDACTION=true
PII_KEEP_EMAIL_DOMAINS=your-municipality.it,pec.your-municipality.it
# Your own switchboard range (digits only): these numbers stay in clear in the logs
PII_KEEP_PHONE_PREFIXES=0123456
# Refuse a question that contains personal data: no search, no model call, nothing logged
PII_BLOCK=true

# Retention of user logs in days (0 = keep forever), applied by scripts/purge_logs.py
# (RETENTION_STATS_DAYS: applied by the API itself)
RETENTION_USAGE_TEXT_DAYS=90
RETENTION_USAGE_DAYS=365
RETENTION_GAPS_DAYS=180
RETENTION_FEEDBACK_DAYS=365
# Texts of a feedback (question, answer excerpt, comment, links, author's name); default: same as the rows
#RETENTION_FEEDBACK_TEXT_DAYS=365
RETENTION_STATS_DAYS=90

# Account the maintenance scripts (purge_logs, adduser) switch to when started as root.
# Empty = the owner of the existing data files.
SERVICE_USER=

# Pilot login (email + password) and email delivery
# The API refuses to start when users.json has accounts but AUTH_ENABLED is not true (a lost .env would
# otherwise open the bot to everybody); ALLOW_ANONYMOUS=true says that an open bot is intended.
AUTH_ENABLED=false
#ALLOW_ANONYMOUS=false
AUTH_SECRET=
AUTH_TOKEN_TTL_DAYS=7
# A session ends after this many minutes without a request (0 = no idle limit); while the person keeps
# using the assistant it is renewed, up to AUTH_TOKEN_TTL_DAYS from the login
AUTH_IDLE_MINUTES=30
# Questions per day per user on /chat and /chat/stream (0 = no limit; per IP if AUTH_ENABLED=false)
DAILY_QUESTION_LIMIT=20
# Accounts not subject to the daily limit (test accounts): ids or e-mails, comma-separated (not names:
# the name is typed by the applicant in the public application form)
#DAILY_LIMIT_EXEMPT=
# Accounts used to try the assistant (ids or e-mails, not names): left out of the users' questions of today, 7 and 30 days
# in the restricted area (still logged and billed)
#TEST_ACCOUNTS=
# Wrong passwords before an account refuses logins, and the window/duration (seconds); reset emails per account per hour
#LOGIN_MAX_FAILURES=10
#LOGIN_LOCK_SECONDS=900
#RESET_EMAILS_PER_HOUR=3
# Content-Security-Policy of the pages: enforce (default) | report-only (the browser logs violations and blocks nothing:
# to try a change) | off. Hosts added for scripts, connections and images (the Matomo server), who may frame the pages.
#CSP_MODE=enforce
#CSP_EXTRA_HOSTS=https://matomo.example.org
#FRAME_ANCESTORS='none'
# Largest request body in bytes (413 above it)
#MAX_BODY_BYTES=131072
# Answers being generated at once: for each user, and in the whole process (over the limit: HTTP 429 "busy")
LLM_MAX_PER_USER=2
LLM_MAX_CONCURRENT=8
SMTP_HOST=
SMTP_PORT=25
SMTP_FROM=
SMTP_USER=
SMTP_PASSWORD=
# STARTTLS on port 587, or implicit TLS (SMTP_SSL) on port 465
SMTP_STARTTLS=false
SMTP_SSL=false
# Login page URL included in the credential emails
PILOT_LOGIN_URL=
# Period of the pilot, free text for the invitation email ("dal 22 ottobre al 18 dicembre 2026"); empty = not mentioned
PILOT_PERIOD=
# Channel with the organisation's news (Telegram channel, newsletter page): the emails to participants
# end with "iscriviti al <NEWS_CHANNEL_NAME>" and this link; empty = no invitation
#NEWS_CHANNEL_URL=https://t.me/example
#NEWS_CHANNEL_NAME=canale Telegram
# Public address of the site, used for the links in emails (password reset).
# Empty = the origin of PILOT_LOGIN_URL; if both are empty no reset link is sent.
PUBLIC_BASE_URL=
# Address notified of every report sent from the widget (empty = none)
FEEDBACK_NOTIFY_EMAIL=
# Limits on the notification e-mails (the reports and applications are stored anyway): one e-mail per
# report in FEEDBACK_NOTIFY_GAP_SECONDS, at most FEEDBACK_NOTIFY_MAX_PER_HOUR report e-mails and
# APPLY_NOTIFY_MAX_PER_HOUR application e-mails per hour (0 = no hourly cap)
#FEEDBACK_NOTIFY_GAP_SECONDS=600
#FEEDBACK_NOTIFY_MAX_PER_HOUR=30
#APPLY_NOTIFY_MAX_PER_HOUR=10
# Maintenance mode: when the model provider refuses to serve (API credit exhausted, key not valid) the chat
# answers "service under maintenance" (HTTP 503, neutral text) for this many seconds, then tries again;
# the alert e-mail (default FEEDBACK_NOTIFY_EMAIL) goes out at most once an hour, plus one when the service is back
#MAINTENANCE_HOLD_SECONDS=600
#MAINTENANCE_ALERT_EMAIL=

# Backend: addresses the API listens on (comma-separated; 0.0.0.0,:: = all interfaces, then restrict port 8000 with the firewall) and port
API_HOST=127.0.0.1,::1
API_PORT=8000
API_CORS_ORIGINS=https://www.your-site.com
# Proxy/load balancer whose X-Forwarded-For is trusted (addresses or networks, comma-separated; never *)
FORWARDED_ALLOW_IPS=127.0.0.1,::1
# Interactive API docs at /docs and /openapi.json (development only; default false)
API_DOCS=false
# Applications to the pilot: public form (POST /apply) that records name, email, age, district and a line
# of text in data/applications.jsonl; one email per application to APPLY_NOTIFY_EMAIL (default
# FEEDBACK_NOTIFY_EMAIL); rows deleted after RETENTION_APPLICATIONS_DAYS (default 90)
#APPLY_ENABLED=true
#APPLY_NOTIFY_EMAIL=
#RETENTION_APPLICATIONS_DAYS=90
# Branding of the password page rendered by the API: logo (absolute path or https) and "how it works" page
#SITE_LOGO_URL=/widget/zautte-logo.svg
#SITE_INFO_URL=/widget/come-funziona.html
# Participation declaration before the first question (pilot): of age, notice read, asks to take part.
# Kept in users.json with date and version; change the version to ask everybody again.
#CONSENT_REQUIRED=true
#CONSENT_VERSION=2026-10-22
#PRIVACY_NOTICE_URL=https://bot.example.org/widget/informativa.html
# Seconds uvicorn waits for the requests in flight on SIGTERM before cutting them (default 15)
#SHUTDOWN_GRACE_SECONDS=15

# Admin key (X-Admin-Key header) for /stats, /gaps, /feedback/{list,negative,resolve},
# /usage/{summary,messages}, /crawl-history and the detailed /health.
# With an empty key all admin requests are refused; set ADMIN_AUTH_DISABLED=true
# to open them instead (development only: refused at startup unless API_HOST is loopback only).
# At least 16 characters, generated, e.g.
#   python -c "import secrets; print(secrets.token_urlsafe(32))"
# A shorter key, one that starts with "cambia", or a placeholder of the docs ("chiave-segreta-qui",
# "your-secret-key-here") stops the API from starting.
ADMIN_API_KEY=
ADMIN_AUTH_DISABLED=false
# Address of the restricted admin area, e.g. /area-riservata (empty = the area is off; the path is
# never written in the code)
ADMIN_PATH=
# Wrong admin keys allowed per address, and the lockout (429) once reached, in seconds
ADMIN_MAX_ATTEMPTS=5
ADMIN_LOCKOUT_SECONDS=900
```

## Key Parameters in `settings.py`

Parameters that are not variables of `.env` (constants in `config/settings.py`, changed in the code): `CRAWL_MAX_PAGES`, `CRAWL_DELAY_SECONDS`, `CRAWL_EXCLUDE_PATTERNS`, `CRAWL_MAX_PATH_DEPTH`, `CHUNK_SIZE`, `CHUNK_OVERLAP`, `EMBEDDING_DIMENSION`, `RETRIEVAL_TOP_K`. The variables of the example above that are not listed in this table are described in the comments of that block.

| Parameter              | Default                        | Description                                          |
|------------------------|--------------------------------|------------------------------------------------------|
| `SITE_URL`             | *(from .env)*                  | Root URL for crawling                                |
| `SITE_NAME`            | *(from .env)*                  | Organization name, used in the prompts and the API title |
| `FEATURE_REQUEST_CONTACT` | *(empty)*                   | Whom to consult about features the assistant does not have (alerts, reminders, saving the conversation…), written as the answer should name them, e.g. `Mario Rossi, the project manager, mario.rossi@example.org` (an email or phone number in it may be given although it is not in the context); empty = the assistant only says the feature is not available. Read at start: changing it needs a restart |
| `CRAWL_MAX_PAGES`      | `0`                            | Maximum pages to crawl (0 = no limit)                |
| `CRAWL_DELAY_SECONDS`  | `0.3`                          | Pause between requests (~3 pages/s)                  |
| `CRAWL_ALLOWED_DOMAINS`| *(from .env)*                  | Domains allowed during crawl: the domain itself and its subdomains, never a look-alike (`example.it.evil.org`) |
| `CRAWL_BLOCK_PRIVATE_IPS` | `true`                      | Refuse hosts that resolve to loopback, private or reserved addresses |
| `CRAWL_PRIVATE_OK_HOSTS` | *(empty)*                    | Exact host names (not their subdomains) that may resolve to a private address (split-horizon DNS) |
| `SERVICE_USER` | *(empty)* | Account that `purge_logs` and `adduser` become when started as root (see [Operations](operations.md)); empty = owner of the existing data files; the script stops if it cannot be determined |
| `CRAWL_MAX_PAGE_MB` / `CRAWL_MAX_FILE_MB` | `20` / `100` | Largest download accepted: pages and feeds / PDFs and other attachments |
| `CRAWL_MAX_DOWNLOAD_SECONDS` | `300` | Longest time of one download; a slower one is dropped |
| `CRAWL_HOST_INTERVAL` | `1.0` | Seconds between two requests of the crawler to the same host (a 429 doubles them for that host, up to 10) |
| `CRAWL_RETRIES` / `CRAWL_RETRY_MAX_WAIT` | `3` / `120` | Attempts again after a 429 or a 5xx, and the longest wait before one (seconds) |
| `CRAWL_REMOVE_MAX_SHARE` | `0.10` | Largest share of the known URLs one crawl may remove (at least 50) |
| `CRAWL_FAILURE_TOLERANCE` | `10` | Failed requests (429, 5xx, network) a crawl may have, or 0.5% of its requests if more, and still remove the URLs it did not reach |
| `CRAWL_HOST_MAX_FAILURES` | `5` | Consecutive failed requests after which a host is not asked again in that crawl (a file over the size limit or a redirect outside the allowed domains is not a failure of the site) |
| `STALE_REMOVAL_MAX_SHARE` / `STALE_REMOVAL_MIN_CHUNKS` | `0.05` / `500` | Largest share of the passages of the crawled sites a sync may remove as gone, and the number always allowed; past that the cleanup is skipped with an error in the log |
| `CRAWL_MAX_QUERY_VARIANTS` | `25` | Query-string variants of one path the crawler follows (endless calendars and filters) |
| `PDF_MAX_PAGES` / `PDF_MAX_CHARS` / `PDF_MAX_SECONDS` | `2000` / `5000000` / `180` | Pages read, characters kept and seconds spent on one PDF; what was read so far is kept |
| `PDF_OCR` / `PDF_OCR_MAX_PAGES` / `PDF_OCR_DPI` / `PDF_OCR_LANG` / `PDF_OCR_MAX_SECONDS` | `auto` / `40` / `200` / `ita` / `180` | OCR of a PDF whose text is missing or not legible (a scan, fonts without a Unicode map): `auto` when `pdftoppm` (poppler-utils) and `tesseract` with the language data are installed, `on` requires them, `off` never; pages rendered, resolution, tesseract language, seconds spent on one file |
| `PDF_QUALITY_FILE` / `PDF_QUALITY_REPORT_TO` | `data/crawl_cache/pdf_quality.jsonl` / `FEEDBACK_NOTIFY_EMAIL` | Where the readers log the PDFs that had no searchable text (scans, fonts without a Unicode map), and who receives the weekly list from `scripts/pdf_quality_report.py` to have them published again as PDF/A |
| `KNOWN_FACTS_REPORT_TO` / `KNOWN_FACTS_REPORT_DAYS` | `FEEDBACK_NOTIFY_EMAIL` / `7` | Who receives the known facts whose `expires` or `review_by` date is near or past (`scripts/known_facts_report.py`), and how many days before a date a fact enters the list |
| `KNOWN_FACTS_WATCH_FILE` / `KNOWN_FACTS_STALE_DAYS` | `data/facts/known_facts_watch.json` / `3` | Where `scripts/known_facts_watch.py` keeps the text of the pages the facts come from, and after how many days a dynamic fact no job has written is listed in the report (0 = never); the lines of a page not to compare (`ignore_lines`) and, for a site, the CSS selector of the text to compare (`content`, host → selector) are in the `facts_watch` key of `crawl_extra.json` |
| `KNOWN_FACTS_DRAFT_MAX` | `0` | How many proposals the report of the known facts asks the model for in one mail, for the pages that changed (`scripts/known_facts_draft.py`): each is a paid request to the model of `LLM_PROVIDER`; the proposals are printed in the mail and never applied; 0 = none |
| `CRAWL_EXCLUDE_PATTERNS`| Lists of patterns to exclude  | URLs to ignore (admin, feeds, images, etc.), plus `exclude_patterns` from `config/crawl_extra.json` |
| `CRAWL_MAX_PATH_DEPTH` | `10`                           | Maximum URL path depth (per-domain limits in `crawl_extra.json`) |
| `CRAWL_PDF_EXCLUDE_PATTERNS` | `pdf_exclude_patterns` in `crawl_extra.json` | Pieces of PDF URLs not to download: the PDF is neither listed among a page's attachments nor followed as a link (since 0.64.3; before, a linked PDF was still downloaded and indexed); for example attachments that are of no use to citizens (theses, technical drawings) |
| `CRAWL_SECTION_RULES`  | `section_rules` in `crawl_extra.json` | Rules that label each page with a `section` from its host name: `[{"host_contains": "suap", "section": "suap"}]`, first match wins, `sito_principale` otherwise |
| `NEWS_SOURCES`         | `news` in `crawl_extra.json`   | Sources of the near-real-time news sync (`scripts.sync news`, see [Operations](operations.md)): `wordpress_api` (base URL of a WordPress REST API, `.../wp-json/wp/v2`), `rss` (feeds of the institutional site), `telegram` (public web preview of the organisation's Telegram channel, `https://t.me/s/<channel>`: only the messages that do not link to a page of the site are indexed), `attachment_hosts` (extra hosts whose PDF/ODT/DOCX attachments are downloaded), `section` (metadata label) |
| `ACTS_SOURCES`         | `acts` in `crawl_extra.json`   | Registers of acts on a Nuvola portal (`scripts.sync acts`, see [Operations](operations.md)): `portal` (base URL), `registers` (`page_id` of each search page, `name` of one act, e.g. `Delibera di Giunta comunale`, and `plural`), `years` (current year and previous ones, default 2), `latest` (acts per register in the «latest acts» fact, default 10), `section`, optional `keywords` and `require_any` of that fact |
| `CRAWL_URL_ALIASES`    | `url_aliases` in `crawl_extra.json` | Hosts that serve the same files under a path prefix (the CMS attachments on `www.`, the API host and the S3 bucket): their URLs are rewritten to `canonical_host`, so each file is fetched and indexed once and attachments on hosts outside `CRAWL_ALLOWED_DOMAINS` are included |
| `CRAWL_PAGE_ALIASES`   | `page_aliases` in `crawl_extra.json` | Forms of one page the CMS serves: `[{"hosts": [...], "canonical_host": "www.…", "strip_path_prefix": "/index.php", "drop_query_params": ["fromService"]}]`. Links on those hosts are rewritten (host, path prefix, parameters that do not change the page), so each page is fetched and indexed once; every key but `hosts` is optional |
| `MIGRATED_DOMAINS`     | empty                          | Domains whose links are hidden from answers and sources |
| `LINK_CHECK`           | `true`                         | Try the links written inside the passages (only those to `SITE_URL` and `CRAWL_ALLOWED_DOMAINS`) and replace with a note the ones that answer 404 or 410 (not the links of a known fact marked `links_checked`, whose job has just read every page it lists), so the answers do not offer them |
| `LINK_CHECK_SECONDS`   | `2`                            | Longest a question waits for links never tried before; a check still running finishes and serves the next question |
| `LINK_CHECK_TTL_HOURS` | `24`                           | How long the result of a check is remembered (in memory; a check without an answer, one hour) |
| `CHUNK_SIZE`           | `800`                          | Not used: chunks are paragraphs of up to 1200 characters (`MAX_PARAGRAPH_CHARS` in `indexer/chunker.py`) |
| `CHUNK_OVERLAP`        | `100`                          | Overlap when splitting long paragraphs (minimum — effective is 150) |
| `OLLAMA_EMBED_MODEL`   | `bge-m3`                       | Embedding model (1024 dim)                           |
| `EMBEDDING_DIMENSION`  | `1024`                         | Embedding vector dimension                           |
| `RETRIEVAL_TOP_K`      | `7`                            | Chunks passed to the LLM per query                   |
| `ATTACHMENT_PASSAGES`  | `2`                            | Passages added from the PDFs linked by the chosen pages (`.env`; 0 = off) |
| `LLM_PROVIDER`         | `ollama`                       | `ollama`, `claude`, `bedrock` or `openai`            |
| `OLLAMA_MODEL`         | `llama3.1:8b`                  | Local LLM model                                      |
| `OLLAMA_CHAT_TIMEOUT`  | `240`                          | Longest time for one answer of the Ollama chat model (seconds) |
| `CLAUDE_MODEL`         | `claude-sonnet-4-6`            | Claude API model                                     |
| `LLM_EFFORT`           | `low`                          | Reasoning effort (`low`/`medium`/`high`) for adaptive-reasoning models (Sonnet 5.x, Opus 4.7 and later) |
| `QUERY_REWRITE`        | `true`                         | Rewrite follow-up questions as standalone queries before retrieval |
| `CLAUDE_REWRITE_MODEL` | `CLAUDE_MODEL`                 | Model used to rewrite follow-up questions (`claude` provider; with Ollama the rewrite uses `OLLAMA_MODEL`) |
| `CLAUDE_MAX_TOKENS`    | `1024`                         | Longest answer of Claude (`claude` and `bedrock` providers), in tokens: an answer that reaches the limit stops halfway |
| `BEDROCK_AWS_REGION`   | `eu-south-1`                   | AWS region for Bedrock (Milan)                       |
| `BEDROCK_MODEL`        | `eu.anthropic.claude-sonnet-4-6` | Bedrock EU cross-region inference profile          |
| `BEDROCK_REWRITE_MODEL`| `BEDROCK_MODEL`                | Model used to rewrite follow-up questions (`bedrock` provider) |
| `OPENAI_BASE_URL`      | empty                          | Base address of an OpenAI-compatible API, up to `/v1` (`openai` provider); the chat is `POST {OPENAI_BASE_URL}/chat/completions` |
| `OPENAI_API_KEY`       | empty                          | Bearer key of that API (`.env` only)                 |
| `OPENAI_MODEL`         | empty                          | Model that writes the answers (`openai` provider)    |
| `OPENAI_REWRITE_MODEL` | `OPENAI_MODEL`                 | Model used to rewrite follow-up questions (`openai` provider) |
| `OPENAI_REASONING_EFFORT` | empty                       | Sent as `reasoning_effort` only when set; `none` turns the reasoning off on models that reason by default |
| `OPENAI_TIMEOUT`       | `120`                          | Longest time for one answer of the `openai` provider (seconds) |
| `OPENAI_PRICE_IN`, `OPENAI_PRICE_OUT` | `0`             | Price per million tokens (input, output) for the cost history of the dashboard, in the currency of the provider's price list |
| `OPENAI_MAX_TOKENS`    | `1024`                         | Longest answer of the `openai` provider, in tokens: a wordier model needs more room to reach the end of the same answer |
| `OPENAI_ANSWER_NOTE`   | empty                          | A reminder for this model only, added after the question in each request for an answer (in service and in the shadow): the rules of the instructions it follows less well than another model, such as the form of address or the length |
| `SHADOW_OPENAI`        | `false`                        | With another provider in service, also sends the questions of logged-in users, in the background, to `OPENAI_MODEL`; the answers are never shown to the users, only compared in the restricted area (see [Privacy and Security](privacy-and-security.md)) |
| `PII_REDACTION`        | `true`                         | Masks tax codes, IBANs, cards, emails, phone numbers |
| `PII_KEEP_EMAIL_DOMAINS` | empty                        | Institutional e-mail domains whose addresses are not masked |
| `PII_KEEP_PHONE_PREFIXES` | empty                       | National prefixes (digits only, comma-separated, e.g. `0735794`) of the institution's own phone numbers, which are not masked; a whole number keeps only that number (e.g. the waste or water company the answers point to): the answers quote them, so a question that repeats one must be accepted and reach the model as typed (the answers themselves are not masked, neither in the log nor in the conversation memory) |
| `PII_BLOCK`            | `true`                         | Refuses a question that contains personal data (no search, no model call, nothing logged), independently of `PII_REDACTION` |
| `SYNC_CONTROL_DIR`     | `/var/db/zautte-sync`          | Where sync jobs that are not root leave `restart`/`reload` requests for the root watchdog |
| `RETENTION_*_DAYS`     | `90` / `365` / `180` / `365` / `90` | Retention of question text, usage, gaps, feedback, and of the most frequent questions and per-user token records in `stats.json` (applied by the API itself) |

Constants in `api/rag.py`, calibrated for `bge-m3`:

| Constant               | Value  | Description                                                    |
|------------------------|--------|----------------------------------------------------------------|
| `MIN_SIMILARITY`       | `0.50` | Chunks with a lower cosine similarity are discarded            |
| `RETRIEVAL_CONFIDENCE` | `0.52` | If even the best chunk is below it, the question is logged as a weak answer in `gaps.jsonl` |
| `VECTOR_WEIGHT` / `BM25_WEIGHT` | `0.6` / `0.4` | Weights of the two rankings in the hybrid search |
| `PDF_PENALTY`          | `0.04` | Subtracted from PDF chunks when re-ranking, so pages come first at similar relevance |
| `LINKED_DOCUMENT_CHARS` / `LINKED_DOCUMENTS` | `40000` / `2` | A document of the index whose link is written in the question is given to the model whole when it is within this many characters (shared among at most this many documents), else its beginning and the passages closest to the question; the same characters for the text of an act asked for by number, from its beginning (see [How it works](how-it-works.md)) |
| `COUNCIL_SESSIONS`     | `council` in `crawl_extra.json` | Calendar of the municipal council sessions (`scripts.council_sessions`, hourly from cron, see [Operations](operations.md)): `convocations_url` (the page that lists the convocations, one link per session grouped under "anno YYYY" headings), optional `link_pattern` (regex a session link must match, default `consiglio`), `keywords` and `require_any` (when the generated fact is injected), `ignore_phrases` (phrases removed from the question before matching; default: the messages of an empty booking calendar, such as «nessun evento») |
| `EVENTS_CALENDAR`      | `events` in `crawl_extra.json` | Events in progress and coming up (`scripts.events_calendar`, hourly from cron, see [Operations](operations.md)): `api_url` (The Events Calendar REST API, `…/wp-json/tribe/events/v1/events`), `calendar_url` (the calendar page linked in the fact), optional `days_ahead` (default 60), `max_description` (characters of each description, default 4000), `keywords` and `require_any` (when the generated fact is injected), `ignore_phrases` (phrases removed from the question before matching; default: the messages of an empty booking calendar, such as «nessun evento») |
| `WEATHER_ALERTS`       | `alerts` in `crawl_extra.json` | Weather and civil protection alerts for today (`scripts.weather_alerts`, every 15 minutes from cron, see [Operations](operations.md)), read from the sources of `news` (`wordpress_api`, `telegram`): `authority` (who issues the alerts, named in the answers, for example `Protezione Civile della Regione …`), optional `authority_url` (where the official bulletins are; the answers may link to it), `days_back` (news of the last N days, default 10), `max_text` (characters of the text of a current alert, default 1500), `title_pattern` (regular expression that makes a title an alert), `keywords` and `require_any` |
| `LATEST_NEWS`          | `latest_news` in `crawl_extra.json` | The latest news (`scripts.latest_news`, every 15 minutes from cron, see [Operations](operations.md)), read from `news.wordpress_api`: optional `count` (articles listed, default 10), `days_back` (default 30), `max_text` (characters of the beginning of each article, default 300), `keywords` and `require_any`; an empty object is not enough to turn the job on, give at least `count` |
| `TENDER_NOTICES`       | `tenders` in `crawl_extra.json` | Tenders open today (`scripts.tender_notices`, hourly from cron, see [Operations](operations.md)): `voceamt` (the pages of the transparency portal that list the tender documents; portal and page come from `amt`), optional `closed_days` (default 60), `undated_days` (default 60), `keywords` and `require_any` |
| `OFFICE_HEADS`         | `offices` in `crawl_extra.json` | Who heads each office (`scripts.office_heads`, daily from cron, see [Operations](operations.md)): `index_urls` (the pages of the site that list the offices), optional `link_pattern` (regex the address of a unit must match, default `/unita_organizzative/[^/?#]+$`), `head_label` (heading of the section that names the head, default `Responsabile`), `delay` (seconds between two requests, default 5), `keywords`, `require_any` and `ignore_phrases`, `aliases` (address or path of the page of a unit → the words people use for it that its page does not carry, e.g. `{"/it/unita_organizzative/organizzazione-e-capitale-umano": ["personale", "risorse umane"]}`: they join the gate of the fact and are written next to the unit; unlike a keyword of `offices.json` they do not make the office suggested for every question with that word) |
| `KNOWN_FACTS_DYNAMIC_FILE` | `data/facts/known_facts_dynamic.json` | Known facts written by jobs, same format as `known_facts.json` plus an `id` per fact; the API checks the file once a minute and rereads it when it changes, without a restart |
| `NEWS_PENALTY`         | `0.04` | Subtracted from news items and their attachments when re-ranking |
| `MIGRATED_PENALTY`     | `0.03` | Subtracted from passages of retired domains (`MIGRATED_DOMAINS`), whose link is dead |

---

← [Installation](installation.md) · [Documentation index](README.md) · [How it works](how-it-works.md) →

## Satisfaction survey

`config/survey.json` (start from `config/survey.example.json`; like the other organisation files it can be a link into your configuration repository) defines the questionnaire served at `/widget/survey.html`:

- `id`: change it to start a new survey (answers and respondents are kept per id); `open`: `false` closes it; `closes`: last day (YYYY-MM-DD, local time) after which it closes by itself (a malformed date keeps it closed);
- `lang`, `title`, `intro` and `labels` (texts of the page: `submit`, `login`, `already`, `thanks`, `anonymous`..., plus `banner` and `dismiss`, the notice the chat widget shows after login while the survey is open and the account has not answered; English by default);
- `exclude_email_domains`: accounts with these email domains cannot answer (e.g. the staff, when the survey is for the citizen volunteers); test accounts (`TEST_ACCOUNTS`) and administrators always can, to see the survey as the respondents do: their answers are marked as tests, not counted, and may be repeated;
- `questions`: each with `id`, `text`, `type` and optional `help` and `required` (default true, false for texts): `scale` (`min`, `max` from 0 to 10, `low`, `high` labels), `choice` (`options`, `multiple`), `text` (`max_length`, at most 3000).

Answers are anonymous: `data/survey.jsonl` keeps only the survey id and the answers. To allow one questionnaire per account, `data/survey_respondents.json` keeps, per survey, a sorted list of HMAC(`AUTH_SECRET`, survey id + account id): with the secret one can check whether a given account answered, never what it answered. The totals are in the People tab of the restricted area.
