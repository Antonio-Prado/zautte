<sub>[Zautte](../README.md) › [Documentation](README.md) › Backend API</sub>

# Backend API

`api/main.py` (with `api/auth.py`) — FastAPI with SSE streaming, rate limiting, user login and admin authentication.

## Starting

```sh
# Development
uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload

# Production (FreeBSD): `service chatbot start` runs start.sh under daemon(8);
# start.sh launches ONE single-worker process listening on IPv4 and IPv6, port 8000:
/opt/chatbot/venv/bin/python -m api.serve api.main:app --host 0.0.0.0 --host :: --port 8000 &
```

`api/serve.py` opens one socket per address and hands both to a single uvicorn server: the uvicorn command line takes only one address, and on FreeBSD `::` does not accept IPv4 connections. Without `--host` it listens on `API_HOST` (`.env`, default `127.0.0.1,::1`, local only): opening it to the network is an explicit choice.

## Endpoints

### `GET /health`

Public liveness check. Without a valid `X-Admin-Key` it returns a minimal view:

```json
{
  "status": "ok",
  "uptime_seconds": 86400,
  "maintenance": false
}
```

`maintenance` is `true` while the chat answers "service under maintenance" because the model provider refuses to serve (API credit exhausted, key not valid; see [Maintenance mode](operations.md#maintenance-mode-model-provider-unavailable)); the widget reads it when the chat opens. The cause is never in the public view.

With a valid `X-Admin-Key` (or when no usable `ADMIN_API_KEY` is set and `ADMIN_AUTH_DISABLED=true`) it also returns the details used by the admin dashboard: `llm_provider`, `hybrid_search`, `indexed_chunks`, `unique_sources`, `doc_types`, `llm_model`, `last_indexed`, `queries_since_restart`, `gaps_total`, `gaps_recent`, `feedback` (`total`/`positive`/`negative`/`resolved`; since 10 October 2026 `negative` counts only the open negatives, the resolved ones are in `resolved` and excluded from `total`), `activity` (response time, top queries, hourly counts, token usage and cost, per-user token history), `top_doc` and `maintenance_info` (`active`, `since`, `reason`: a fixed description of the cause, the provider's message stays in the log).

---

### `GET /client-ip`

Public. Returns the caller's IP address as the API sees it, shown in the page footer (`site-footer.js`); behind the load balancer it is the address forwarded in `X-Forwarded-For` (trusted only from `FORWARDED_ALLOW_IPS`). Sent with `Cache-Control: no-store`.

```json
{ "ip": "203.0.113.7" }
```

---

### `POST /chat`

Complete response (non-streaming). Waits for the full response before replying.

**Daily limit**: `DAILY_QUESTION_LIMIT` questions per day (default 20) per logged-in user, shared by `/chat` and `/chat/stream`; per client IP when `AUTH_ENABLED=false`. Accounts listed in `DAILY_LIMIT_EXEMPT` (ids or e-mails, never names, which applicants choose; test accounts) are not counted. Over the limit: `429` with `{"detail": {"error": "daily_limit", "limit": 20}}` and `Retry-After` set to the seconds until midnight; the widget shows a localised message with the number of questions per day (and, for `busy`, a message asking to try again in a moment). **Concurrent answers**: at most `LLM_MAX_PER_USER` (default 2) for each user and `LLM_MAX_CONCURRENT` (default 8) in the whole process; over the limit: `429` with `{"detail": {"error": "busy"}}` and `Retry-After: 5`, before any daily quota is used. See [Rate Limiting](privacy-and-security.md#rate-limiting). **Maintenance mode**: while the model provider refuses to serve, `503` with `{"detail": {"error": "maintenance", "message": "<neutral text>"}}` and `Retry-After: 300`, before any quota is used and without calling the model; the request that first meets the provider's refusal gets the same `503` (its quota is given back). See [Maintenance mode](operations.md#maintenance-mode-model-provider-unavailable).

**Request:**
```json
{
  "question": "And how much does it cost?",
  "cid": "9f1c2b7a4d3e8a10"
}
```

- `question`: string 1–1000 characters
- `cid`: optional conversation id, the one returned with the previous answer. The server keeps the last 3 turns of each conversation in memory (two hours, lost on restart, tied to the user) and uses them as context; a missing, expired or foreign id starts a new conversation. The old `history` field is still accepted but ignored: the client cannot decide what the assistant "said"
- **Authentication**: with `AUTH_ENABLED=true`, `Authorization: Bearer <token>` (from `POST /auth/login`) is required; otherwise `401`
- Personal data recognizable in `question` is masked before reaching the model, the logs and the conversation memory (`api/pii.py`)

**Response:**
```json
{
  "answer": "An identity card can be requested at the Registry Office...",
  "sources": [
    {"title": "Electronic Identity Card", "url": "https://...", "score": 0.87}
  ],
  "language": "en",
  "rid": "a1b2c3d4e5f6",
  "cid": "9f1c2b7a4d3e8a10",
  "blocked": false,
  "link_hosts": ["www.example.com"]
}
```

`link_hosts` lists the hosts the answer may link to: the site's own and those that appear in what the model was given, never one that only the user's question mentions. The widget shows a link to any other host as plain text with the host written out. A phone number that is not in what the model was given is replaced in the answer with "(numero non presente nelle fonti)" ("(number not in the sources)" in English). When nothing relevant is found the reply is a fixed text with no model call, in `/chat` as in `/chat/stream`.

If `PII_BLOCK` is on and the question contains personal data, the reply is a fixed refusal message with `"blocked": true` and an empty `sources` list. The question is not searched, sent to the model, stored, or counted against the daily limit. On `/chat/stream` the same message arrives as a single `token` event followed by `sources` (with `blocked: true`) and `done`.

`sources` lists the sources the answer cites (by link, by title, through a link written inside the passage, or, for an act of the transparency section, by its number and date: «Delibera n. 147 del 12/10/2026», since 0.62.4), not every passage given to the model; when it cites none, the known facts it was given, otherwise nothing (since 0.10.8). In `sources`, `url` is empty for documents on `MIGRATED_DOMAINS` (title only). `rid` identifies the question in `usage.jsonl`, `answers.jsonl`, `gaps.jsonl`, `feedback.jsonl` and the API log; pass it to `POST /feedback` so that the question can later be deleted everywhere with `POST /usage/forget`.

Messages with no question in them (greetings, thanks, compliments, goodbyes, insults: "ciao", "grazie", "bravo", "sei inutile") get a fixed reply with no retrieval and no model call, and are not logged as content gaps (`api/smalltalk.py`). A message counts as such only if it is short and made only of those words plus a few fillers: a single content word ("grazie, e per la TARI?") sends it down the normal path.

---

### `POST /chat/stream`

Streaming response via **Server-Sent Events (SSE)**. This is the endpoint the widget uses.

**Daily limit, request and authentication**: same as `/chat` (one counter for both).

**Event stream** (each event is followed by a blank line):
```
data: {"link_hosts": ["www.example.com"]}
data: {"token": "An "}
data: {"token": "identity "}
data: {"token": "card "}
...
data: {"sources": [{"title": "...", "url": "...", "score": 0.87}], "rid": "a1b2c3d4e5f6", "cid": "9f1c2b7a4d3e8a10", "language": "en"}
data: {"done": true}
```

While waiting, the server sends `: keep-alive` comments every 15 seconds. If generation fails mid-stream:
```
data: {"error": "Errore durante la generazione"}
data: {"done": true}
```

Errors before the stream starts (400/401/422/429/500/503) are returned as normal JSON responses. If the provider refuses at the start of the stream, the stream carries `{"error": "maintenance", "token": "<neutral text>"}` and then `{"done": true}`; the widget shows the maintenance notice. When nothing relevant is found, the stream contains a single fallback token ("Non ho trovato informazioni specifiche…", plus the suggested office) and an empty `sources` list.

---

### `POST /feedback`

Saves a 👍/👎 rating. With `AUTH_ENABLED=true` it requires `Authorization: Bearer <token>`.

**Rate limit**: 60 requests/hour per IP.

**Request:**
```json
{
  "question": "How do I apply for an identity card?",
  "answer": "An identity card can be requested...",
  "rating": -1,
  "comment": "The opening hours are out of date",
  "urls": ["https://www.example.org/registry-office"],
  "rid": "a1b2c3d4e5f6"
}
```

- `rating`: `1` (positive) or `-1` (negative)
- `comment` (optional, max 2000 characters) and `urls` (optional; http/https only, max 5 kept) can also be added later with `POST /feedback/detail`
- `rid`: the question's id from `/chat` or `/chat/stream`; stored only if it is 12 hex characters. With `AUTH_ENABLED=true` it is required and must belong to an answer given to the caller: `400` if missing, `403` if the answer is not found for this user

**Response:** `{"ok": true, "id": "3f9c2a1b7d4e"}`

One vote per user per answer: a second rating from the same user with the same `rid` replaces the previous one (same `id`) instead of adding a row, so repeated clicks on 👍 or a change of mind do not inflate the counters. Entries without `uid` or `rid` are kept one per row. The counters in `/health` and `/feedback/list` and the list in `/feedback/negative` apply the same rule when reading, so rows written before 12/10/2026 are counted once as well.

Saved in `data/feedback.jsonl`: the question (personal data masked, first 200 characters), the first 100 characters of the answer and, with login enabled, the user's id and name. A 👎 with a comment or links sends an email to `FEEDBACK_NOTIFY_EMAIL` (if SMTP is configured).

---

### `GET /stats` *(admin)*

Vector store statistics.

```
Headers: X-Admin-Key: <ADMIN_API_KEY>
```

```json
{"collection": "numpy_store", "total_chunks": 5420, "unique_sources": 1830, "doc_types": {"html": 4100, "pdf": 1320}}
```

---

### `GET /gaps?limit=50` *(admin)*

Latest questions with no retrieved content (`chunks: 0`) or only weakly relevant content (`weak: true`): content gaps to fill. Returns the last `limit` entries, oldest first.

```json
{
  "gaps": [
    {"ts": "2026-04-08T10:23:00+02:00", "query": "library hours", "chunks": 0, "weak": false, "rid": "a1b2c3d4e5f6"}
  ],
  "total": 42
}
```

---

### `GET /feedback/negative?limit=200` *(admin)*

Negative feedback (👎) not yet marked as resolved, with the author, comment and links reported by the user. Used by the admin view of the dashboard.

```json
{
  "items": [
    {
      "id": "3f9c2a1b7d4e",
      "ts": "2026-04-22T18:03:50+02:00",
      "question": "How do I book an appointment?",
      "answer_preview": "You can book...",
      "user": "Mario Rossi",
      "comment": "The booking link is missing",
      "urls": ["https://www.example.org/appointments"],
      "resolved": false
    }
  ],
  "total_negative": 8,
  "total": 30
}
```

`total_negative` counts the open (unresolved) negatives; `total` counts all feedback entries.

---

### `GET /feedback/list?limit=100` *(admin)*

Full list of received feedback (all ratings) with positive/negative count.

```json
{
  "feedback": [...],
  "total": 156,
  "positive": 134,
  "negative": 22
}
```

---

### `POST /usage/forget` *(admin)*

Deletes questions on request, without restarting the API: removes them from `usage.jsonl`, `answers.jsonl`, `shadow.jsonl`, `notices.jsonl`, `gaps.jsonl` and `feedback.jsonl` (with the "resolved" marks of the deleted feedback), then from this process's memory (the most-frequent-questions counter saved in `stats.json`, and the response cache). The API log only contains the question id, never its text.

```json
{"uid": "eb3903878af10b34", "last": 1, "dry_run": true}
```

- Selection: `rids` (list of question ids), or `uid` with `last` (the user's last N questions), `all` (all their questions and feedback) or `ts` (exact `usage.jsonl` timestamps)
- `dry_run`: only returns what would be deleted
- With `uid` and `all`, the usage records of that user kept in `stats.json` (`token_history`: time, model, tokens, cost) are removed too. With the other selections they stay until `RETENTION_STATS_DAYS` expires, because they carry no question id: they are accounting data, not the content of a question
- The memory part assumes a single API process (`api/serve.py`): with several workers, the others keep their counters and cache until they restart
- Entries written before 5 October 2026 have no `rid`: they are matched by user, text and time (gap within 5 minutes, feedback after the question). Questions from anonymous visitors are only in `gaps.jsonl` and can only be found by `rid`

**Response:** the questions found (`ts`, `rid`, `q`), how many entries were (or would be) removed from each file (`usage`, `answers`, `gaps`, `feedback`, `resolved`), how many were removed from memory (`memory`) and `dry_run`.

Use it through `scripts/forget.py` (see [Operations](operations.md#deleting-questions-on-request)).

---

### `GET /shadow?limit=50&offset=0` *(admin)*

Comparison of the model in service with the one under comparison (`SHADOW_OPENAI`, see [Privacy and Security](privacy-and-security.md)). `items`: the questions that have a shadow answer, most recent first, each with `user`, `q`, `primary` (the answer the user received: `model`, `a`, `first_ms`, `total_ms`) and `shadow` (the answer of the other model, never shown to the users: the same fields plus `tokens_in`, `tokens_out`, `cost` and, when the call failed, `error`). `summary`: `total`, `errors`, `timed` (questions timed for both), the median times of the two models, `shadow_faster`, `shadow_cost`, `shadow_model`, `enabled`.

### Other endpoints

| Endpoint | Access | Description |
|---|---|---|
| `POST /auth/login` | public (10/min per IP) | Body `{"email", "password"}` → `{"token", "name", "expires_in"}` (`expires_in`: seconds of validity without further requests); `400` if `AUTH_ENABLED=false`, `401` on wrong credentials |
| `POST /auth/forgot` | public (5/hour per IP) | Body `{"email"}`: emails a single-use link (valid 30 minutes) to choose a new password, only if SMTP is configured and `PUBLIC_BASE_URL` (or `PILOT_LOGIN_URL`) gives the address for the link (the `Host` header of the request is never used); the mail is sent after the reply; the password is NOT changed until the link is used; always the same generic reply; `400` if `AUTH_ENABLED=false` |
| `GET /auth/reset` | public | The page where the new password is chosen (at least 10 characters). The emailed link carries the token in the fragment (`/auth/reset#token=...`), which browsers do not send to servers or proxies; the page reads it and sends it with `POST /auth/reset`, which answers `400` if the link is invalid, expired or already used |
| `POST /auth/reset` | public (10/hour per IP) | Body `{"token", "password"}`: sets the password, ends the user's older sessions and makes the link useless |
| `POST /auth/logout` | user | Revokes the token of the request (listed in `data/revoked_tokens.json` until it would have expired); the widget calls it when the user signs out |
| `GET /auth/me` | user | Current user `{"uid", "name"}`; `401` if the token is missing or expired |
| `POST /feedback/detail` | user (60/hour per IP) | Body `{"id", "comment", "urls"}`: adds a comment and links to the caller's own feedback |
| `GET /auth/me` | user | Identity of the session; `consent_required` says whether the participation declaration is still to be made (with `CONSENT_REQUIRED`), `privacy_notice_url` where the notice is, `daily_limit` the questions allowed per day (`DAILY_QUESTION_LIMIT`, shown by the widget in the declaration; `0` for an account in `DAILY_LIMIT_EXEMPT`) |
| `POST /auth/consent` | user | Body `{"adult": true, "notice_read": true}`: records the participation declaration (date, `CONSENT_VERSION`) in `users.json`; both must be true |
| `POST /apply` | public (`APPLY_ENABLED`) | Body `{"name", "email", "age", "district"?, "usage"?, "adult": true, "notice_read": true, "website": ""}`: records an application to the pilot (`applications.jsonl`), emails `APPLY_NOTIFY_EMAIL`; 5 per hour per client; `website` is a hidden field a robot fills (then nothing is recorded). An email with an application still to decide, or with an account, is not recorded again and not emailed again; the answer is the same `{"ok": true}`, so the form does not tell who applied. After a rejection the same email can apply again |
| `GET /survey` | user | Questions and texts of the satisfaction survey (`config/survey.json`); 404 when there is none |
| `GET /survey/me` | user | `{"id", "open", "eligible", "answered"}` for this account |
| `POST /survey` | user | Body `{"survey": id, "answers": {question id: value}}`: stores the answers without the account (`survey.jsonl`); 409 when the account already answered, 10 per hour |
| `GET /survey/results` | admin | Totals per question, test accounts excluded |
| `GET /applications` | admin | Applications received, newest first, with `pending` |
| `POST /applications/accept` | admin | Body `{"id"}`: creates the account and sends the invitation with the link to choose the password (like `adduser --send-email`) |
| `POST /applications/reject` | admin | Body `{"id"}`: marks it as not selected (nothing is sent) |
| `POST /feedback/resolve` | admin | Body `{"ts", "question", "id"?, "note"?, "notify"?}` (`id` is the one returned by `GET /feedback/negative`; the mark is kept under it, older marks under time and question): marks a negative feedback as resolved and, unless `notify` is `false`, emails the reporter with the optional note |
| `GET /usage/summary` | admin | Per-user usage (messages, active days, first/last seen, including registered users who never wrote; `test` on the accounts of `TEST_ACCOUNTS`), daily totals, and `recent`: the users' questions of today, of the last 7 and of the last 30 days and the users active in the last 30, without the test accounts (`test_messages` counts theirs) |
| `GET /usage/messages?limit=300&offset=0&retrieved=true` | admin | Questions typed by logged-in users, newest first, each with the answer given (`a`, `sources`, `partial` if it was cut short; since 0.64.0 also the fixed replies shown in place of an answer or after one that stopped: `notice` is `blocked`, `maintenance`, `daily_limit`, `busy` or `error`, `notice_text` the sentence in Italian, `notice_by_widget` says the widget wrote it in the user's language, and a refused question has an empty `q`; since 7 October 2026) and `retrieved`, the sources of every passage given to the model (since 0.10.8). `offset` skips that many messages to read the next page; `retrieved=false` leaves the passages out, about half of the payload (the restricted area reads pages of 100 this way). `latest` is the timestamp of the newest message and, with `since=<timestamp>`, `new` counts the messages arrived after it without the test accounts, whose messages carry `test: true`. Since 0.19.0 the answer also carries `seen` (mark of the last look at the log) and `fresh` (keys `rid|ts|uid` of the messages still highlighted as new), kept on the server so every device shows the same marks; without `since`, `new` is counted against the stored mark |
| `POST /usage/messages/seen` | admin | Body `{"ts"}` (the `latest` of `GET /usage/messages`): moves the mark of the last look forward; the messages arrived after the previous mark (test accounts left out) become `fresh`. Returns `{seen, fresh}` (since 0.19.0) |
| `POST /usage/messages/opened` | admin | Body `{"key"}`: the message is no longer highlighted on any device. Returns `{fresh}` (since 0.19.0) |
| `GET /crawl-history` | admin | Recent crawl/indexing events read from `/var/log/chatbot-sync.log`, plus the current progress |
| `POST /admin/reload` | admin | Reloads the vector store from disk without restarting the API (used by `scripts.sync news`); returns the store statistics plus `reloaded` (`false` if the files were unreadable and the previous store stays in memory) |
| `GET /` | public | `302` redirect to `/widget/dashboard.html` (also answers `HEAD`) |
| `GET /docs` | public, only with `API_DOCS=true` | Swagger UI (schema at `/openapi.json`); off by default, so in production both return `404` |

"user" means: with `AUTH_ENABLED=true`, `Authorization: Bearer <token>` is required; with `AUTH_ENABLED=false` the endpoint is open. With `CONSENT_REQUIRED=true`, `/chat` and `/chat/stream` also need the participation declaration: until it is made they answer `403` with `{"detail": {"error": "consent_required"}}`, and the widget shows the declaration form (of age, notice read, asks to take part); `POST /auth/login` returns `consent_required` and `privacy_notice_url` too. Changing `CONSENT_VERSION` asks everybody again.

## Admin Authentication

Admin-only endpoints: `/stats`, `/gaps`, `/feedback/negative`, `/feedback/list`, `/feedback/resolve`, `/usage/summary`, `/usage/messages`, `/usage/forget`, `/shadow`, `/crawl-history`, `/admin/reload`. They require either the session of an account with the administrator role (`Authorization: Bearer <token>` from `POST /auth/login`, for a user with `"admin": true` in `users.json`) or the `X-Admin-Key` header with the value of `ADMIN_API_KEY` from `.env`; otherwise they return `403`. The role is read from `users.json` on every request, so taking it away (or a password change) closes the admin routes at once; a session without the role does not count. Every admin request other than a read is logged with who made it (the account's name and id, or `admin key`). `POST /auth/login` and `GET /auth/me` return `admin: true` for such accounts. `/health` is public but returns its detailed view only to an administrator or with a valid key.

If `ADMIN_API_KEY` is empty, shorter than 16 characters or a placeholder (it starts with "cambia"), every admin request is refused (the detailed `/health` stays hidden); a non-empty key that is too short or a placeholder also stops the API from starting. Only when no usable key is set and `ADMIN_AUTH_DISABLED=true` (development only) are all admin endpoints and the detailed `/health` open to anyone; with a valid key the flag has no effect.

**Lockout.** Clients are told apart by address (IPv6: by /64 network); besides, after `100` wrong keys from all clients together within the lockout window every request from outside that carries a key is refused until it ends. A wrong key counts as a failed attempt for the client address. After `ADMIN_MAX_ATTEMPTS` (default 5) within `ADMIN_LOCKOUT_SECONDS` (default 900) that address gets `429` with `Retry-After`, even with the right key, on every admin endpoint. A request without a key is not an attempt: it gets the ordinary `403` (or the public `/health` answer) whatever the state of the blocks, so a block can never take the health check down. Counts are kept in memory (they restart with the service); localhost, used by the maintenance scripts, is never locked.

**Restricted area.** With `ADMIN_PATH` set (for example `/area-riservata`), `GET <ADMIN_PATH>` serves a page that only asks for an administrator's email and password (or, as a fallback, the key), and `GET <ADMIN_PATH>/dati` (administrator session or admin key required) returns `{css, html, js}`: the panel, its script and its styles, which are in no public page. Without `ADMIN_PATH` the area is off. Unknown paths and methods answer with a plain HTML `404`/`405` page.

## User Authentication

With `AUTH_ENABLED=true`, `/chat`, `/chat/stream`, `/feedback`, `/feedback/detail` and `/auth/me` require `Authorization: Bearer <token>`, obtained from `POST /auth/login`. Tokens are signed with HMAC-SHA256 using `AUTH_SECRET` (at least 16 characters, otherwise the API refuses to start and no token is signed or accepted) and valid for `AUTH_IDLE_MINUTES` minutes (default 30). A request made with a valid token is use of the session: when the token is older than a minute, the successful response carries a fresh one in the `X-Auth-Token` header (exposed to cross-origin pages), which the client keeps in place of the old one; the widget, the survey page and the restricted area do so, and the periodic refresh of the restricted area does not count as use. A session left idle for `AUTH_IDLE_MINUTES` therefore ends, and one in use lasts at most `AUTH_TOKEN_TTL_DAYS` days (default 7) from the login; `AUTH_IDLE_MINUTES=0` removes the idle limit and tokens last `AUTH_TOKEN_TTL_DAYS`. A longer token issued before the limit was set or shortened ends with it. A session stops working earlier after `POST /auth/logout` (every token renewed from the same login is revoked), when its user is removed from `users.json`, or when that user's password changes (`auth_version` in `users.json`, raised by the password reset and by `adduser` on an existing user, and repeated in the token). `users.json` is written atomically, under a lock. Users are stored in `data/users.json` (password hashed with scrypt) and managed with `python -m scripts.adduser`. A missing, invalid or expired token returns `401`; so does every request while `users.json` is missing, unreadable or invalid. `python -m scripts.adduser --send-email` emails an invitation with a single-use link to choose the password (`--invite-hours`); no password is ever sent by email. `--admin <email>` gives an existing user the administrator role and `--no-admin <email>` takes it away; `--list` marks administrators with `[admin]`.

## CORS

The CORS middleware uses `API_CORS_ORIGINS` (comma-separated, no spaces; default `http://localhost:8000`). In production, set the exact site domain. Allowed methods: `GET`, `POST`, `OPTIONS`; allowed request headers: `Content-Type` and `Authorization`; credentials (cookies) are not allowed. `X-Admin-Key` is not an allowed header, so browsers can call the admin endpoints only from the API's own origin (e.g. the dashboard served at `/widget/dashboard.html`).

## Shutdown

SIGTERM is handled by uvicorn: it stops accepting connections, waits for the requests in flight up to `SHUTDOWN_GRACE_SECONDS` (default 15; a streamed answer still running is then cut, and recorded as partial) and runs the shutdown part of the lifespan. `service chatbot stop` and `restart` therefore end the service cleanly within those seconds.

## Static Files

The whole `widget/` directory is served by FastAPI under `/widget/` (`chatbot-widget.js`, `site-footer.js`, the pages, logos and icons). Every response has `Cache-Control: no-cache`, so browsers revalidate each time (304 if unchanged) and updates show up without a forced reload.

---

← [How it works](how-it-works.md) · [Documentation index](README.md) · [Frontend Widget](widget.md) →
