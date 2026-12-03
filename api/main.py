"""
Zautte FastAPI backend.

Endpoints:
  POST /chat          → complete answer (JSON)
  POST /chat/stream   → streaming answer (Server-Sent Events)
  GET  /health        → service status
  GET  /stats         → vector store statistics
  POST /usage/forget  → deletion of questions on request (admin)
"""

import asyncio
import datetime
import json
import logging
import os
import re
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, Security
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

sys.path.insert(0, str(Path(__file__).parent.parent))

from api import (
    applications,
    auth,
    conversations,
    csp,
    llm_gate,
    maintenance,
    notices,
    quota,
    shadow,
    survey,
)
from api.admin_guard import check_admin_key
from api.aio import to_thread_uncancellable
from api.applications import ApplyRequest
from api.auth import require_participant, require_user
from api.bodylimit import BodyLimitMiddleware
from api.clientkey import client_key
from api.datalog import forget
from api.filelock import file_lock
from api.limiter import limiter
from api.pii import BLOCK_MESSAGE, contains_personal, redact
from api.rag import (
    answer,
    expire_and_save_stats,
    forget_queries,
    forget_usage_of,
    get_activity_stats,
    get_query_count,
    shown_sources,
)
from api.safefile import dump_line, ensure_private, write_text_atomic
from config.settings import (
    ADMIN_API_KEY,
    ADMIN_PATH,
    API_CORS_ORIGINS,
    API_DOCS,
    AUTH_ENABLED,
    BEDROCK_MODEL,
    CLAUDE_MODEL,
    DAILY_QUESTION_LIMIT,
    FRAME_ANCESTORS,
    INSTANCE_DIR,
    LLM_PROVIDER,
    OLLAMA_MODEL,
    OPENAI_BASE_URL,
    OPENAI_MODEL,
    SITE_NAME,
    TEST_ACCOUNTS,
    now_local,
)
from indexer.embedder import query_embedding_status
from indexer.vector_store import EMBEDDINGS_FILE, get_stats, get_top_doc, is_bm25_active

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
# Everything the API writes (questions, answers, feedback, users) is for its owner only: another
# account in the shared data group, such as the sync account, must not read it.
os.umask(0o077)

log = logging.getLogger(__name__)

_startup_time = now_local()
_DATA_DIR = Path(__file__).parent.parent / "data"

# --- Admin endpoint authentication ---
_api_key_header = APIKeyHeader(name="X-Admin-Key", auto_error=False)


_admin_bearer = HTTPBearer(auto_error=False)


def admin_identity(request: Request, key: str | None,
                   cred: HTTPAuthorizationCredentials | None) -> str | None:
    """Who is asking for an admin route, or None. Two ways in: the session of an account with
    the administrator role ("admin": true in users.json, checked on every request), or the
    admin key (with a limit on wrong attempts, see api/admin_guard.py) for the scripts on the
    server and as a fallback. A session without the role does not count: the key decides."""
    if cred is not None and (cred.scheme or "").lower() == "bearer" and cred.credentials:
        claims = auth.admin_claims(cred.credentials)
        if claims is not None:
            auth.note_activity(request, claims)
            return f"{claims.get('name') or '?'} ({claims.get('uid')})"
    return "admin key" if check_admin_key(request, key) else None


async def require_admin(request: Request, key: str | None = Security(_api_key_header),
                        cred: HTTPAuthorizationCredentials | None = Security(_admin_bearer)):
    """Dependency protecting the admin endpoints: an administrator's session or the admin key.
    Every change (anything but a read) is logged with who made it."""
    who = admin_identity(request, key, cred)
    if who is None:
        raise HTTPException(status_code=403, detail="Accesso non autorizzato")
    if request.method not in ("GET", "HEAD"):
        log.info("Admin action %s %s by %s", request.method, request.url.path, who)


def _loopback_only(hosts: str) -> bool:
    """True if every address in API_HOST (comma-separated) is a loopback one."""
    names = [h.strip().strip("[]").lower() for h in hosts.split(",") if h.strip()]
    return bool(names) and all(h in ("127.0.0.1", "::1", "localhost") for h in names)


@asynccontextmanager
async def lifespan(app: FastAPI):

    from api.auth import auth_secret_ok
    if AUTH_ENABLED and not auth_secret_ok():
        raise RuntimeError("AUTH_ENABLED=true needs AUTH_SECRET of at least 16 characters: refusing to start")
    from api.admin_guard import admin_key_ok
    if ADMIN_API_KEY and not admin_key_ok():
        raise RuntimeError("ADMIN_API_KEY is a placeholder or shorter than 16 characters: refusing to start "
                           "(generate one, e.g. python -c 'import secrets; print(secrets.token_urlsafe(32))')")
    from config.settings import ADMIN_AUTH_DISABLED, API_HOST
    if ADMIN_AUTH_DISABLED and not _loopback_only(API_HOST):
        # a development switch must not survive into an installation reachable from the network
        raise RuntimeError("ADMIN_AUTH_DISABLED=true opens every admin route: allowed only with API_HOST on "
                           "loopback (127.0.0.1, ::1): refusing to start")
    from api.auth import _read_users
    if not AUTH_ENABLED and (_read_users() or []) and os.getenv("ALLOW_ANONYMOUS", "").lower() != "true":
        # accounts exist but the gate is off: .env was probably not read (permissions after a deploy)
        raise RuntimeError("users.json has accounts but AUTH_ENABLED is not true (is .env readable?): "
                           "refusing to start; set ALLOW_ANONYMOUS=true if the gate is meant to be open")
    from api.datalog import (
        ANSWERS_FILE,
        APPLICATIONS_FILE,
        FEEDBACK_FILE,
        GAPS_FILE,
        NOTICES_FILE,
        RESOLVED_FILE,
        SHADOW_FILE,
        USAGE_FILE,
    )
    from config.settings import USERS_FILE
    for problem in await asyncio.to_thread(
            ensure_private, [USAGE_FILE, ANSWERS_FILE, SHADOW_FILE, NOTICES_FILE, GAPS_FILE, FEEDBACK_FILE, RESOLVED_FILE, APPLICATIONS_FILE,
                             USERS_FILE, USERS_FILE.parent / "revoked_tokens.json",
                             USERS_FILE.parent / "stats.json", survey.ANSWERS_FILE, survey.RESPONDENTS_FILE]):
        log.error("Data file: %s", problem)
        if "owned by uid" in problem or "not a regular file" in problem:
            # a file of another account (or a link) where the API keeps its users and logs: refuse to
            # read it as if it were ours
            raise RuntimeError(f"refusing to start: {problem}")
    log.info("Starting chatbot...")
    if shadow.enabled():
        log.info("Shadow answers on: the questions of logged-in users also go to %s", OPENAI_MODEL)
    if LLM_PROVIDER == "openai" and not (OPENAI_BASE_URL and OPENAI_MODEL):
        log.error("LLM_PROVIDER=openai needs OPENAI_BASE_URL and OPENAI_MODEL: no question can be answered")
    try:
        from indexer.embedder import check_ollama_embed
        if check_ollama_embed():
            stats = get_stats()
            log.info(f"Ready. Ollama reachable. Vector store: {stats['total_chunks']} chunks.")
        else:
            log.warning("Ollama not reachable at startup. Make sure 'ollama serve' is running.")
    except Exception:
        log.exception("Error during startup")
    await asyncio.to_thread(quota.load)

    async def _expire_stats_forever():
        while True:
            expire_and_save_stats()   # in the loop thread, where the counters are changed
            await asyncio.sleep(6 * 3600)

    stats_task = asyncio.create_task(_expire_stats_forever())

    # SIGTERM is left to uvicorn: it stops accepting, lets the requests in flight finish (up to
    # the graceful timeout set in api/serve.py) and then runs the rest of this function
    yield

    stats_task.cancel()
    log.info("Chatbot stopped.")


app = FastAPI(
    title=f"Zautte – {SITE_NAME}" if SITE_NAME else "Zautte",
    description="API di Zautte, assistente virtuale RAG.",
    version="1.0.0",
    lifespan=lifespan,
    # /docs and /openapi.json only with API_DOCS=true (development)
    docs_url="/docs" if API_DOCS else None,
    openapi_url="/openapi.json" if API_DOCS else None,
    redoc_url=None,
)

_panel_dir = Path(__file__).parent.parent / "admin_panel"
_instance = Path(INSTANCE_DIR) if INSTANCE_DIR else None


def _panel_file(name: str, optional: bool = False) -> str:
    """Restricted-area file: the installation's (INSTANCE_DIR/admin_panel)
    if present, otherwise the generic one from the repository. With optional=True a
    missing file yields an empty string."""
    for base in ([_instance / "admin_panel"] if _instance else []) + [_panel_dir]:
        if (base / name).is_file():
            return (base / name).read_text(encoding="utf-8")
    if optional:
        return ""
    raise FileNotFoundError(name)


if ADMIN_PATH:
    # Restricted-area address: it comes from .env and is not written in the code.
    @app.get(ADMIN_PATH, include_in_schema=False)
    async def area_page():
        """Page with only the key form. The rest (panel, script,
        styles) is received from <address>/dati with a valid key."""
        try:
            html = _panel_file("login.html")
        except OSError as e:
            log.error("Login page not readable: %s", e)
            raise HTTPException(status_code=404, detail="Not Found")
        # The page runs its own inline script and, after the key is accepted, the script of the panel
        # that /dati delivers as text: both are named by hash, nothing else inline can run here.
        try:
            panel_js = _panel_file("panel.js")
        except OSError:
            panel_js = ""
        # not embeddable in other pages, no <base> or plugin injection, forms only to us
        policy = csp.headers_for(html, [csp.script_hash(panel_js)] if panel_js else None, frame_ancestors="'none'")
        return HTMLResponse(html, headers={"Cache-Control": "no-store", **policy})

    @app.get(ADMIN_PATH + "/dati", include_in_schema=False)
    async def area_dati(_: None = Security(require_admin)):
        """Styles, HTML and JavaScript of the restricted area: they are in no public
        page, they are received only with a valid key (and with the address not blocked)."""
        try:
            parts = {k: _panel_file("panel." + k) for k in ("css", "html", "js")}
            # installation changelog: optional, at the end of the panel
            parts["html"] += _panel_file("changelog.html", optional=True)
        except OSError as e:
            log.error("Dashboard not readable: %s", e)
            raise HTTPException(status_code=500, detail="Pannello non disponibile")
        return JSONResponse(parts, headers={"Cache-Control": "no-store"})


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    """Headers that apply to every response."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    # Framing: CSP frame-ancestors says it, but only while CSP_MODE enforces it; the older header
    # keeps the pages out of foreign frames in every mode (omitted when FRAME_ANCESTORS names
    # other sites: there CSP is the only way to say it)
    if response.headers.get("content-type", "").startswith("text/html"):
        xfo = {"'none'": "DENY", "'self'": "SAMEORIGIN"}.get(FRAME_ANCESTORS)
        if xfo:
            response.headers.setdefault("X-Frame-Options", xfo)
    # Anything asked with a key or a token (statistics, messages, answers) is for that
    # requester only: no proxy or browser cache may keep it
    if request.headers.get("x-admin-key") or request.headers.get("authorization"):
        response.headers.setdefault("Cache-Control", "private, no-store")
    # A session in use is renewed: the token that replaces the one presented (AUTH_IDLE_MINUTES)
    renewed = getattr(request.state, "auth_renewed", None)
    if renewed and response.status_code < 400:
        response.headers[auth.RENEWED_TOKEN_HEADER] = renewed
    return response


class _MaskSecretsInAccessLog(logging.Filter):
    """The password-reset link carries its token in the query string: uvicorn would
    write it to the access log (kept for a year). Any `token=` / `key=` value is hidden."""
    _SECRET = re.compile(r"([?&](?:token|key)=)[^&\s\"]+", re.IGNORECASE)

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(self._SECRET.sub(r"\1[hidden]", a) if isinstance(a, str) else a
                                for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(_MaskSecretsInAccessLog())


app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


_NOT_FOUND_PAGE = (
    '<!DOCTYPE html><html lang="it"><head><meta charset="utf-8"><title>Pagina non trovata</title>'
    '<meta name="robots" content="noindex"></head><body style="font-family:Arial,sans-serif;'
    'text-align:center;padding:15vh 20px;color:#333"><h1 style="color:#003366">404</h1>'
    '<p>La pagina richiesta non esiste.</p></body></html>'
)


@app.exception_handler(StarletteHTTPException)
async def not_found_page(request: Request, exc: StarletteHTTPException):
    """Nonexistent path or method: generic page instead of FastAPI's JSON
    (does not reveal which framework the service is written with). Errors raised on purpose by the
    endpoints, with their own message, stay in JSON."""
    if (exc.status_code, exc.detail) in ((404, "Not Found"), (405, "Method Not Allowed")):
        return HTMLResponse(_NOT_FOUND_PAGE, status_code=exc.status_code)
    return await http_exception_handler(request, exc)

class _RevalidatedStaticFiles(StaticFiles):
    """Static files with Cache-Control: no-cache: the browser may cache them but
    revalidates them on every open (304 response if unchanged), so updated pages and
    scripts arrive immediately without forcing a reload."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _with_csp(response):
    """Content-Security-Policy on the HTML pages, computed from the file being served."""
    file = getattr(response, "path", None)
    if file and str(file).lower().endswith(".svg") and response.status_code == 200:
        # an SVG opened directly is a document that could run scripts: none allowed
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
        return response
    if file and str(file).lower().endswith(".html") and response.status_code == 200:
        try:
            text = Path(file).read_text(encoding="utf-8")
        except OSError:
            return response
        response.headers.update(csp.headers_for(text))
    return response


class _OverlayStaticFiles(_RevalidatedStaticFiles):
    """Like _RevalidatedStaticFiles, but first looks for the file in the installation's
    folder (INSTANCE_DIR/widget) and uses the generic one only if it is missing."""

    def __init__(self, directory: str, overlay: str | None = None):
        super().__init__(directory=directory)
        self._overlay = StaticFiles(directory=overlay) if overlay else None

    async def get_response(self, path, scope):
        if self._overlay is not None:
            try:
                response = await self._overlay.get_response(path, scope)
                if response.status_code != 404:
                    response.headers["Cache-Control"] = "no-cache"
                    return _with_csp(response)
            except StarletteHTTPException as e:
                if e.status_code != 404:
                    raise
        return _with_csp(await super().get_response(path, scope))


# Serves the JS widget as a static file (GET /widget/chatbot-widget.js)
_widget_dir = Path(__file__).parent.parent / "widget"
_widget_overlay = _instance / "widget" if _instance and (_instance / "widget").is_dir() else None
if _widget_dir.exists():
    app.mount("/widget", _OverlayStaticFiles(str(_widget_dir), str(_widget_overlay) if _widget_overlay else None),
              name="widget")


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def root(request: Request):
    """Whoever opens just the domain (https://bot.example.it/) lands on the login
    page instead of a 404. Temporary (302): the root may serve something else.
    The query string passes through intact (e.g. ?tracker_install_check=… from the Matomo test)."""
    query = request.url.query
    return RedirectResponse("/widget/dashboard.html" + ("?" + query if query else ""), status_code=302)

app.add_middleware(BodyLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=API_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=[auth.RENEWED_TOKEN_HEADER],
)

# User authentication router (POST /auth/login, GET /auth/me)
app.include_router(auth.router)
# Satisfaction survey (GET /survey, GET /survey/me, POST /survey)
app.include_router(survey.router)


# ---------------------------------------------------------------------------
# Request/response models
# ---------------------------------------------------------------------------

class FeedbackRequest(BaseModel):
    question: str = Field(..., max_length=1000)
    answer: str = Field(..., max_length=5000)
    rating: int = Field(..., ge=-1, le=1, description="-1=negativo, 1=positivo")
    comment: str | None = Field(None, max_length=2000,
                                description="perché la risposta non va bene (facoltativo)")
    urls: list[str] = Field(default_factory=list,
                            description="pagine con l'informazione corretta (facoltative)")
    rid: str | None = Field(None, max_length=32,
                            description="identificativo della domanda, dalla risposta di /chat")


class FeedbackDetailRequest(BaseModel):
    id: str = Field(..., max_length=32)
    comment: str | None = Field(None, max_length=2000)
    urls: list[str] = Field(default_factory=list)


_HISTORY_MAX_CHARS = 2000


class HistoryMessage(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str

    @field_validator("content")
    @classmethod
    def _truncate(cls, v: str) -> str:
        # The widget sends back the bot's answers in full: beyond the limit we truncate
        # instead of rejecting (with max_length the question following a long
        # answer failed with 422).
        return v[:_HISTORY_MAX_CHARS]


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000,
                          description="La domanda del visitatore")
    history: list[HistoryMessage] = Field(
        default=[],
        max_length=6,
        description="Ignorata: la cronologia la tiene il server (campo cid)"
    )
    cid: str = Field(default="", max_length=32,
                     description="Identificativo di conversazione ricevuto con la risposta precedente")


class Source(BaseModel):
    title: str
    url: str
    score: float


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]
    language: str
    rid: str = ""
    cid: str = ""
    blocked: bool = False
    link_hosts: list[str] = []


class MessagesSeenRequest(BaseModel):
    ts: str = Field(..., max_length=64, description="timestamp of the newest message shown (the `latest` of GET /usage/messages)")


class MessageOpenedRequest(BaseModel):
    key: str = Field(..., max_length=256, description="`rid|ts|uid` of the message opened in the log")


class ForgetRequest(BaseModel):
    rids: list[str] = Field(default_factory=list, max_length=1000)
    uid: str | None = Field(None, max_length=64)
    last: int = Field(0, ge=0, le=100000, description="le ultime N domande dell'utente")
    all: bool = Field(False, description="tutte le domande e i feedback dell'utente")
    ts: list[str] = Field(default_factory=list, max_length=1000,
                          description="timestamp esatti delle voci di usage.jsonl dell'utente")
    dry_run: bool = False


_RID_RE = re.compile(r"[0-9a-f]{12}")


def _take_question(request: Request, user: dict) -> str:
    """Counts the question against the daily limit (api/quota.py) and returns its
    key, so it can be given back if the answer fails; 429 if today's limit is
    already reached (the widget shows the message with the number of questions)."""
    if quota.exempt(user):
        return ""          # test account: nothing counted, nothing to give back
    key = quota.key_for(user, client_key(request))
    if not quota.take(key):
        log.info("Limit of %d questions per day reached (%s)",
                 DAILY_QUESTION_LIMIT, "user" if key.startswith("uid:") else "IP")
        raise HTTPException(
            status_code=429,
            detail={"error": "daily_limit", "limit": DAILY_QUESTION_LIMIT},
            headers={"Retry-After": str(quota.seconds_to_midnight())},
        )
    return key


def _free_text(text: str) -> str:
    """Free text sent with a feedback (comment, answer excerpt): the personal data the question
    filters know are masked, and a text that contains any is replaced altogether, as a question
    with personal data is not accepted. Otherwise it would sit in feedback.jsonl, the admin panel and the
    notification emails."""
    if not text:
        return text
    if contains_personal(text):
        return "[commento rimosso: conteneva dati personali]"
    return redact(text)


def _maintenance_error() -> HTTPException:
    """503 with a neutral text: the model provider is refusing to serve (see api/maintenance)."""
    return HTTPException(status_code=503,
                         detail={"error": "maintenance", "message": maintenance.MESSAGE_IT},
                         headers={"Retry-After": "300"})


def _take_slot(request: Request, user: dict) -> str:
    """A slot for an answer in progress (api/llm_gate.py); 429 "busy" if the user or the
    service has too many answers at once. Nothing is counted against the daily limit."""
    who = user.get("uid") or client_key(request)
    sid = llm_gate.acquire(who)
    if sid is None:
        raise HTTPException(status_code=429, detail={"error": "busy"}, headers={"Retry-After": "5"})
    return sid


def _blocked_for_pii(question: str) -> str | None:
    """If the question contains personal data (PII_BLOCK) returns the rid with which
    it was discarded: no search, no model call, the text is not
    recorded and the daily limit is not touched."""
    if not contains_personal(question):
        return None
    rid = secrets.token_hex(6)
    log.info("Question %s discarded: contains personal data", rid)
    return rid


def _new_rid() -> str:
    """Identifier of a question: the same in usage.jsonl, gaps.jsonl,
    feedback.jsonl and the API log (see api/datalog.py)."""
    return secrets.token_hex(6)


async def _notice(user: dict, kind: str, question: str = "", rid: str | None = None,
                  limit: int = 0) -> None:
    """Records the fixed reply the user is shown in place of an answer (api/notices.py), so that
    the log of the messages of the restricted area shows it. Never the text of a refused
    question."""
    await to_thread_uncancellable(notices.record, user.get("uid"), rid or _new_rid(), kind,
                                  question, limit, _DATA_DIR / "notices.jsonl")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

def _read_jsonl(path: Path) -> list[dict]:
    """Reads a JSONL file tolerating empty or malformed lines (append-only file:
    a line may be left truncated by a crash). Synchronous function: in async
    endpoints call it with asyncio.to_thread so as not to block the event loop."""
    entries: list[dict] = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    log.debug("Malformed JSONL line in %s ignored", path.name)
                    continue
                if isinstance(obj, dict):
                    entries.append(obj)
    except OSError as e:
        log.warning("Could not read %s: %s", path, e)
    return entries


def _grep_lines(path: Path, markers: tuple[str, ...]) -> list[str]:
    """Lines of `path` containing at least one of the markers (read line by line,
    the file may weigh tens of MB). Synchronous: call with asyncio.to_thread."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return [ln.rstrip("\n") for ln in fh if any(m in ln for m in markers)]
    except OSError as e:
        log.warning("Could not read %s: %s", path, e)
        return []


def _read_gaps_count() -> int:
    f = _DATA_DIR / "gaps.jsonl"
    return len(_read_jsonl(f)) if f.exists() else 0


def _read_recent_gaps(n: int) -> list[dict]:
    f = _DATA_DIR / "gaps.jsonl"
    if not f.exists():
        return []
    recent = []
    for e in reversed(_read_jsonl(f)):
        if "query" in e:
            recent.append({"ts": e.get("ts", ""), "query": e["query"]})
        if len(recent) >= n:
            break
    return list(reversed(recent))


def _read_feedback_summary() -> dict:
    """Panel counters: `negative` counts only thumbs-down NOT yet
    resolved by the administrator (since 10/10/2026); resolved ones are in
    `resolved`, outside the count and the total. One vote per user and
    answer (since 12/10/2026: repeated clicks on the thumb do not add up)."""
    from api.feedback_store import dedup
    f = _DATA_DIR / "feedback.jsonl"
    pos = neg = res = 0
    if f.exists():
        from api.feedback_store import is_resolved
        resolved = _load_resolved_negative()
        for e in dedup(_read_jsonl(f)):
            if e.get("rating") == 1:
                pos += 1
            elif e.get("rating") == -1:
                if is_resolved(e, resolved):
                    res += 1
                else:
                    neg += 1
    return {"total": pos + neg, "positive": pos, "negative": neg, "resolved": res}


def _load_user_names() -> dict[str, str]:
    """Map of user id -> name from data/users.json (empty if absent).

    Used only in admin responses: the data files (usage.jsonl, stats.json)
    contain the opaque id, the name is resolved at display time."""
    users_file = _DATA_DIR / "users.json"
    names: dict[str, str] = {}
    if users_file.exists():
        try:
            for u in json.loads(users_file.read_text(encoding="utf-8")):
                names[u.get("id")] = u.get("name", "")
        except (OSError, ValueError, TypeError, AttributeError) as e:
            log.warning("users.json not readable: %s", e)
    return names


def _test_uids() -> set[str]:
    """Ids of the accounts listed in TEST_ACCOUNTS (by id or e-mail, never by the name the applicant
    typed), from data/users.json; an id that is no longer there counts as well."""
    if not TEST_ACCOUNTS:
        return set()
    uids = set(TEST_ACCOUNTS)
    users_file = _DATA_DIR / "users.json"
    if users_file.exists():
        try:
            for u in json.loads(users_file.read_text(encoding="utf-8")):
                if any(str(u.get(k) or "").strip().lower() in TEST_ACCOUNTS for k in ("id", "email")):
                    uids.add(u.get("id"))
        except (OSError, ValueError, TypeError, AttributeError) as e:
            log.warning("users.json not readable: %s", e)
    return uids


def _log_usage(uid: str, question: str, lang: str | None = None,
               response_ms: int | None = None, rid: str | None = None) -> None:
    """Records a per-user usage event in data/usage.jsonl.

    Includes the TEXT of the question (for the pilot review), in addition to the opaque
    user id, question identifier, timestamp and metrics. Name/email stay
    in users.json and are resolved at display time only in the dashboard (admin view).
    """
    if not uid or uid == "anon":
        return
    f = _DATA_DIR / "usage.jsonl"
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        question = question or ""
        entry: dict = {
            "ts": now_local().isoformat(timespec="seconds"),
            "uid": uid,
            "q": question[:1000],
            "q_len": len(question),
        }
        if lang:
            entry["lang"] = lang
        if response_ms is not None:
            entry["response_ms"] = response_ms
        if rid:
            entry["rid"] = rid
        with file_lock(f), open(f, "a", encoding="utf-8") as fh:
            fh.write(dump_line(entry) + "\n")
    except (OSError, TypeError, ValueError) as e:
        log.warning("Usage logging failed: %s", e)


def _log_answer(uid: str, rid: str, text: str, sources: list | None = None,
                partial: bool = False, retrieved: list | None = None) -> None:
    """Records the answer given to a question in data/answers.jsonl (since 07/10/2026).

    One line per answer: time, opaque user id, the question's `rid` (the same as in
    usage.jsonl), answer text as the user saw it, and sources
    (title and link): `sources` those shown under the answer, `retrieved` those of every passage
    given to the model. Only for authenticated users, like usage.jsonl. With
    `partial` the answer was interrupted (error or user gone) and the text
    is what arrived up to that point. The text is recorded as it was sent, with no masking
    (since 0.63.0): whoever checks the answers must read what the user was given. A question with
    a personal datum the filters recognise is refused or masked before it reaches the model, so
    what the mask hid here was mostly data of the sources (an office's phone number or address,
    but also a tax code or a private address quoted from a published act, now kept in clear until
    the answers expire).
    """
    if not uid or uid == "anon" or not rid:
        return
    f = _DATA_DIR / "answers.jsonl"
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        entry: dict = {
            "ts": now_local().isoformat(timespec="seconds"),
            "uid": uid,
            "rid": rid,
            "a": (text or "")[:20000],
            "sources": [{"title": s.get("title", ""), "url": s.get("url", "")}
                        for s in (sources or []) if isinstance(s, dict)],
        }
        if retrieved is not None:
            entry["retrieved"] = [{"title": s.get("title", ""), "url": s.get("url", "")}
                                  for s in retrieved if isinstance(s, dict)]
        if partial:
            entry["partial"] = True
        with file_lock(f), open(f, "a", encoding="utf-8") as fh:
            fh.write(dump_line(entry) + "\n")
    except (OSError, TypeError, ValueError) as e:
        log.warning("Answer logging failed: %s", e)


@app.get("/health")
async def health(request: Request, key: str | None = Security(_api_key_header),
                 cred: HTTPAuthorizationCredentials | None = Security(_admin_bearer)):
    """Public liveness (minimal). Operational details (statistics, queries,
    feedback, costs) are returned ONLY with a valid admin key, so as not to
    expose them to anyone who knows the URL."""
    base = {
        "status": "ok",
        "uptime_seconds": int((now_local() - _startup_time).total_seconds()),
        # True while the chat answers "service under maintenance" (the cause stays private)
        "maintenance": maintenance.active(),
    }

    is_admin = admin_identity(request, key, cred) is not None
    if not is_admin:
        return base

    base["maintenance_info"] = maintenance.status()   # since when and why: admin only
    llm_info = {"ollama": OLLAMA_MODEL, "bedrock": BEDROCK_MODEL,
                "openai": OPENAI_MODEL}.get(LLM_PROVIDER, CLAUDE_MODEL)
    activity = get_activity_stats()   # in-memory counters of this process: read on the loop
    # Walking the whole index and reading the data files takes a while: in a worker thread,
    # so the other requests are not held up meanwhile.
    slow = await asyncio.to_thread(_health_admin_details)
    # Token history: resolve the user id to a name (only here, admin view).
    names = slow.pop("names")
    activity["token_history"] = [
        {**e, "user": names.get(e.get("uid"), e.get("uid", "")) or ""}
        for e in activity.get("token_history", [])
    ]

    base.update({
        "llm_provider": LLM_PROVIDER,
        "shadow_model": OPENAI_MODEL if shadow.enabled() else "",
        "hybrid_search": is_bm25_active(),
        "llm_model": llm_info,
        "queries_since_restart": get_query_count(),
        "activity": activity,
        "embedding": query_embedding_status(),
        **slow,
    })
    return base


def _health_admin_details() -> dict:
    """The slow part of the admin view of /health (index walk, data files), off the event loop."""
    stats = get_stats()
    last_indexed = None
    if EMBEDDINGS_FILE.exists():
        mtime = EMBEDDINGS_FILE.stat().st_mtime
        last_indexed = (datetime.datetime.fromtimestamp(mtime, tz=datetime.UTC)
                        .astimezone().strftime("%d/%m/%Y %H:%M"))
    return {
        "indexed_chunks": stats["total_chunks"],
        "unique_sources": stats["unique_sources"],
        "doc_types": stats["doc_types"],
        "last_indexed": last_indexed,
        "gaps_total": _read_gaps_count(),
        "gaps_recent": _read_recent_gaps(5),
        "feedback": _read_feedback_summary(),
        "top_doc": get_top_doc(),
        "names": _load_user_names(),
    }


@app.get("/client-ip")
async def client_ip(request: Request):
    """Client IP address as seen by the API, shown in the footer of the
    pages. Behind the load balancer it is the one forwarded in X-Forwarded-For (only
    from the addresses in FORWARDED_ALLOW_IPS). Public: it tells each caller only their
    own address."""
    ip = request.client.host if request.client else ""
    return JSONResponse({"ip": ip}, headers={"Cache-Control": "no-store"})


@app.post("/admin/reload")
async def admin_reload(_: None = Security(require_admin)):
    """Reloads the vector store from disk without restarting the API: used by
    `scripts.sync news` after indexing the new news items. Response: the
    store statistics and `reloaded` (false if the files were unreadable and
    the previous version stays in memory)."""
    from api.rag import clear_response_cache
    from indexer.vector_store import reload
    result = await asyncio.to_thread(reload)
    if result.get("reloaded"):
        clear_response_cache()   # cached answers may refer to passages the new index dropped
    return {"ok": True, **result}


@app.get("/stats")
async def stats(_: None = Security(require_admin)):
    """Statistics on the indexed content."""
    return get_stats()


@app.get("/gaps")
async def gaps(limit: int = Query(50, ge=1, le=10000), _: None = Security(require_admin)):
    """Unanswered queries — useful to identify content gaps."""
    gaps_file = _DATA_DIR / "gaps.jsonl"
    if not gaps_file.exists():
        return {"gaps": [], "total": 0}
    entries = await asyncio.to_thread(_read_jsonl, gaps_file)
    return {"gaps": entries[-limit:], "total": len(entries)}


@app.post("/feedback")
@limiter.limit("60/hour")
async def feedback(request: Request, req: FeedbackRequest, background_tasks: BackgroundTasks,
                   user: dict = Security(require_user)):
    """Saves the user's feedback (thumbs up/down). With login enabled it also records
    who gave it (the colleague's name), so the administrator knows whom
    to ask. Comment and URL may arrive here or later, with
    POST /feedback/detail. A second vote by the same user on the same
    answer (same rid) replaces the first instead of adding to it. Returns
    the id of the feedback just saved."""
    from api import feedback_store as fs
    entry = {
        "ts": fs.now_iso(),
        "rating": req.rating,
        "question": redact(req.question)[:200],
        "answer_preview": _free_text(req.answer[:100]),
        "uid": user.get("uid", ""),   # the name is resolved at display time, like usage.jsonl
    }
    if req.rid and _RID_RE.fullmatch(req.rid):
        from api.datalog import answer_owner
        owner = await asyncio.to_thread(answer_owner, req.rid)
        # with login, the vote must be on an answer that was given to this user
        if (owner and owner != entry["uid"]) or (AUTH_ENABLED and not owner):
            raise HTTPException(status_code=403, detail="Risposta non trovata per questo utente")
        entry["rid"] = req.rid
        # what the administrator reads is what the server logged, not what the browser says
        from api.datalog import logged_exchange
        question, answer = await asyncio.to_thread(logged_exchange, req.rid)
        if question:
            entry["question"] = redact(question)[:200]
        if answer:
            # the answer log is not masked: the excerpt kept with a feedback still is
            entry["answer_preview"] = _free_text(redact(answer)[:100])
    elif AUTH_ENABLED:
        raise HTTPException(status_code=400, detail="Identificativo della risposta mancante")
    comment = _free_text(fs.clean_comment(req.comment))
    urls = [u for u in fs.clean_urls(req.urls[:20]) if redact(u) == u]
    if comment:
        entry["comment"] = comment
    if urls:
        entry["urls"] = urls
    entry = await asyncio.to_thread(fs.append, entry)
    if req.rating == -1 and (comment or urls):
        background_tasks.add_task(_notify_feedback, entry)
    return {"ok": True, "id": entry["id"]}


@app.post("/feedback/detail")
@limiter.limit("60/hour")
async def feedback_detail(request: Request, req: FeedbackDetailRequest, background_tasks: BackgroundTasks,
                          user: dict = Security(require_user)):
    """Attaches to an already recorded feedback the reason (free text) and the links
    to the pages with the correct information. Only the feedback's author.
    If FEEDBACK_NOTIFY_EMAIL is set, notifies the administrator by email."""
    from api import feedback_store as fs
    comment = _free_text(fs.clean_comment(req.comment))
    urls = [u for u in fs.clean_urls(req.urls[:20]) if redact(u) == u]
    if not comment and not urls:
        raise HTTPException(status_code=400, detail="Nessun dettaglio da salvare")
    entry = await asyncio.to_thread(fs.attach_details, req.id, user.get("uid", ""), comment, urls)
    if entry is None:
        raise HTTPException(status_code=404, detail="Feedback non trovato")
    background_tasks.add_task(_notify_feedback, entry)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Applications to the pilot (APPLY_ENABLED)
# ---------------------------------------------------------------------------
@app.post("/apply")
@limiter.limit("5/hour")
async def apply(request: Request, req: ApplyRequest, background_tasks: BackgroundTasks):
    """Records the application of a citizen who asks to take part (public, with APPLY_ENABLED).
    Always answers ok to a robot that fills the hidden field, without recording anything, and
    to an application repeated by the same email (one still waiting, or an account): the answer
    does not tell who applied."""
    from config.settings import APPLY_ENABLED
    if not APPLY_ENABLED:
        raise HTTPException(status_code=404, detail="Not Found")
    why = applications.validate(req)
    if why == "spam":
        return {"ok": True}
    if why:
        raise HTTPException(status_code=400, detail=why)
    entry, repeated = await asyncio.to_thread(applications.store, req)
    if entry is None:
        log.info("Repeated application not recorded (%s)", repeated)
        return {"ok": True}
    log.info("Application %s recorded", entry["id"])
    background_tasks.add_task(_notify_application, entry)
    return {"ok": True}


def _notify_application(entry: dict) -> None:
    """Email to the administrator for a new application (background)."""
    from api.auth import public_base
    from api.mailer import send_email, smtp_configured
    from config.settings import APPLY_NOTIFY_EMAIL
    if not APPLY_NOTIFY_EMAIL or not smtp_configured():
        return
    from api import notify_guard
    if not notify_guard.application_ok():
        log.info("Application %s: notification skipped (hourly limit reached; it is in the restricted area)",
                 entry.get("id", ""))
        return
    # The restricted area accepts or rejects with a click (card "Volunteer applications")
    area = f"{public_base()}{ADMIN_PATH}" if ADMIN_PATH and public_base() else ""
    how = (f"Per accettarla (crea l'account e invia il link per la password) o rifiutarla apri "
           f"l'area riservata, scheda «Volunteer applications»:\n  {area}\n" if area else "")
    body = (f"Nuova candidatura alla sperimentazione ({entry.get('ts', '')[:16].replace('T', ' ')}).\n\n"
            f"Nome: {entry.get('name', '')}\nEmail: {entry.get('email', '')}\nEtà: {entry.get('age', '')}\n"
            f"Quartiere: {entry.get('district', '') or '(non indicato)'}\n"
            f"Uso dei servizi: {entry.get('usage', '') or '(non indicato)'}\n\n"
            f"{how}"
            f"Dal server: venv/bin/python -m scripts.applications --accept {entry.get('id', '')}\n"
            f"Per vedere tutte le candidature in attesa: venv/bin/python -m scripts.applications\n")
    try:
        send_email(APPLY_NOTIFY_EMAIL, "Zautte — nuova candidatura", body)
    except Exception:
        log.warning("Application notification not sent to %s", APPLY_NOTIFY_EMAIL, exc_info=True)


@app.get("/applications")
async def applications_list(_: None = Security(require_admin)):
    """Applications received, newest first — admin only."""
    rows = await asyncio.to_thread(applications.list_all)
    return {"applications": list(reversed(rows)), "pending": sum(1 for r in rows if r.get("status", "new") == "new")}


class ApplicationDecision(BaseModel):
    id: str = Field(..., max_length=32)


@app.post("/applications/accept")
async def applications_accept(req: ApplicationDecision, _: None = Security(require_admin)):
    """Creates the account for an application and sends the invitation — admin only."""
    from api.mailer import send_invitation, smtp_configured
    if not smtp_configured():
        raise HTTPException(status_code=503, detail="SMTP non configurato: impossibile inviare l'invito")
    try:
        user, link = await asyncio.to_thread(applications.accept, req.id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    try:
        await asyncio.to_thread(send_invitation, user["email"], user["name"], link, applications.INVITE_HOURS)
    except Exception as e:
        log.warning("Invitation not sent to the accepted applicant", exc_info=True)
        raise HTTPException(status_code=502, detail="Account creato ma invito non inviato: riprova con adduser --send-email") from e
    await asyncio.to_thread(applications.mark, req.id, "accepted")
    return {"ok": True, "email": user["email"]}


@app.post("/applications/reject")
async def applications_reject(req: ApplicationDecision, _: None = Security(require_admin)):
    """Marks an application as not selected — admin only. Nothing is sent."""
    if await asyncio.to_thread(applications.mark, req.id, "rejected") is None:
        raise HTTPException(status_code=404, detail="Candidatura non trovata")
    return {"ok": True}


@app.get("/survey/results")
async def survey_results(_: None = Security(require_admin)):
    """Totals of the satisfaction survey (anonymous answers, tests excluded) — admin only."""
    d = await asyncio.to_thread(survey.load_definition)
    if d is None:
        return {"configured": False}
    return {"configured": True, **await asyncio.to_thread(survey.results, d)}


def _notify_feedback(entry: dict) -> None:
    """Email to the administrator for a report. Runs in the background after
    the HTTP response: a slow or down relay must never block the colleague."""
    from api.mailer import send_feedback_notification, smtp_configured
    from config.settings import FEEDBACK_NOTIFY_EMAIL, PILOT_LOGIN_URL
    if not FEEDBACK_NOTIFY_EMAIL or not smtp_configured():
        return
    from api import notify_guard
    if not notify_guard.feedback_ok(str(entry.get("id", ""))):
        log.info("Feedback %s: notification skipped (limit reached; the report is in the restricted area)",
                 entry.get("id", ""))
        return
    try:
        named = {**entry, "user": _load_user_names().get(entry.get("uid", "")) or entry.get("user", "")}
        send_feedback_notification(FEEDBACK_NOTIFY_EMAIL, named, PILOT_LOGIN_URL)
    except Exception:
        log.warning("Feedback notification not sent to %s", FEEDBACK_NOTIFY_EMAIL, exc_info=True)


def _resolved_negative_file():
    from api.feedback_store import RESOLVED_FILE
    return RESOLVED_FILE


def _load_resolved_negative() -> set[str]:
    """Returns the set of ts::question keys already resolved."""
    from api.feedback_store import load_resolved
    return load_resolved()


@app.get("/feedback/negative")
async def feedback_negative(limit: int = Query(200, ge=1, le=10000), _: None = Security(require_admin)):
    """Questions with negative feedback not yet resolved, with author, comment
    and links reported by the colleague. Admin only."""
    from api import feedback_store as fs
    items, open_negative, total = fs.negative_open(_load_resolved_negative(), limit, names=_load_user_names())
    return {"items": items, "total_negative": open_negative, "total": total}


# Longest resolution note: checked on the request only, the record and the email keep it whole.
_RESOLVE_NOTE_MAX = 2000


class ResolveRequest(BaseModel):
    ts: str = Field(..., max_length=30)
    question: str = Field(..., max_length=1000)
    id: str | None = Field(None, max_length=32, description="identificativo della segnalazione")
    note: str | None = Field(None, max_length=_RESOLVE_NOTE_MAX,
                             description="nota per il collega, inclusa nell'email di riscontro")
    notify: bool = Field(True, description="invia l'email di riscontro a chi ha segnalato")


@app.post("/feedback/resolve")
async def feedback_resolve(req: ResolveRequest, background_tasks: BackgroundTasks,
                           _: None = Security(require_admin)):
    """Marks a negative feedback as resolved — admin only. If the feedback has
    an author with an email (login enabled) and `notify` is true, sends them a
    reply email with the optional note. Returns `notified` = email being sent."""

    f = _resolved_negative_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    # The lock is taken and released in the worker thread, never held by the event loop across an
    # await: a second request waiting for it would otherwise block the loop, and with it the release.
    return await asyncio.to_thread(_resolve_under_lock, f, req, background_tasks)


def _resolve_under_lock(f, req: "ResolveRequest", background_tasks: BackgroundTasks) -> dict:
    with file_lock(f):   # purge_logs and forget rewrite the same file from another process
        return _resolve_locked(f, req, background_tasks)


def _resolve_locked(f, req: "ResolveRequest", background_tasks: BackgroundTasks) -> dict:
    import json as _json

    from api import feedback_store as fs
    existing: list[dict] = []
    if f.exists():
        try:
            existing = _json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = []
    entry = (fs.find_by_id(req.id) if req.id else None) or fs.find_entry(req.ts, req.question)
    key = fs.entry_key(entry) if entry else fs.resolved_key(req.ts, req.question)
    done = {e.get("key") for e in existing if isinstance(e, dict)}
    if key in done or (entry and fs.is_resolved(entry, done)):
        return {"ok": True, "notified": False}

    note = (req.note or "").strip()
    record = {"key": key, "ts": req.ts, "resolved_at": fs.now_iso()}
    if note:
        record["note"] = note
    notified_to = ""
    if req.notify and entry and entry.get("uid"):
        from api.auth import get_user_by_id
        u = get_user_by_id(entry["uid"])
        if u and u.get("email"):
            notified_to = u["email"]
            background_tasks.add_task(_notify_resolved, u["email"], u.get("name") or entry.get("user", ""),
                                      entry, note)
    if notified_to:
        record["notified"] = notified_to
    existing.append(record)
    write_text_atomic(f, _json.dumps(existing, ensure_ascii=False, indent=2))
    return {"ok": True, "notified": bool(notified_to)}


def _notify_resolved(to: str, name: str, entry: dict, note: str) -> None:
    """Reply email to the colleague, in the background. Replies go
    to the administrator (Reply-To = FEEDBACK_NOTIFY_EMAIL)."""
    from api.mailer import send_feedback_resolved, smtp_configured
    from config.settings import FEEDBACK_NOTIFY_EMAIL, PILOT_LOGIN_URL
    if not smtp_configured():
        return
    try:
        send_feedback_resolved(to, name, entry, note, PILOT_LOGIN_URL, reply_to=FEEDBACK_NOTIFY_EMAIL)
    except Exception:
        # the user id, not the address: the API log is kept far longer than this failure matters
        log.warning("Acknowledgement email not sent (feedback %s, user %s)", entry.get("id", ""),
                    entry.get("uid", ""), exc_info=True)


@app.get("/feedback/list")
async def feedback_list(limit: int = Query(100, ge=1, le=10000), _: None = Security(require_admin)):
    """List of feedback received — admin only. One vote per user and answer."""
    from api.feedback_store import dedup
    feedback_file = _DATA_DIR / "feedback.jsonl"
    if not feedback_file.exists():
        return {"feedback": [], "total": 0, "positive": 0, "negative": 0}
    names = _load_user_names()
    entries = [{**e, "user": names.get(e.get("uid", "")) or e.get("user", "")}
               for e in dedup(await asyncio.to_thread(_read_jsonl, feedback_file))]
    positive = sum(1 for e in entries if e.get("rating") == 1)
    negative = sum(1 for e in entries if e.get("rating") == -1)
    return {
        "feedback": entries[-limit:],
        "total": len(entries),
        "positive": positive,
        "negative": negative,
    }


@app.get("/usage/summary")
async def usage_summary(_: None = Security(require_admin)):
    """Per-user usage summary — admin only.

    Aggregates data/usage.jsonl (opaque ids + metrics) resolving names from
    data/users.json. Returns: messages per user, first/last access,
    active days, and the daily trend (active users + messages).
    """
    from collections import defaultdict

    usage_file = _DATA_DIR / "usage.jsonl"
    names = _load_user_names()

    per_user: dict[str, dict] = defaultdict(
        lambda: {"messages": 0, "first_seen": None, "last_seen": None, "days": set()}
    )
    day_users: dict[str, set] = defaultdict(set)
    day_msgs: dict[str, int] = defaultdict(int)
    total = 0

    entries = await asyncio.to_thread(_read_jsonl, usage_file) if usage_file.exists() else []
    # the users' questions of today, of the last 7 and of the last 30 days (server calendar), without
    # the test accounts: the counter of /health is everything since the start, tests included
    tests = _test_uids()
    today = now_local().date()
    since = {k: (today - datetime.timedelta(days=n - 1)).isoformat()
             for k, n in (("today", 1), ("last_7_days", 7), ("last_30_days", 30))}
    recent = dict.fromkeys(since, 0)
    recent_users: set[str] = set()
    test_messages = 0
    for e in entries:
        uid = e.get("uid")
        ts = e.get("ts", "")
        if not uid:
            continue
        day = ts[:10]
        if uid in tests:
            test_messages += 1
        else:
            for k, first in since.items():
                if day >= first:
                    recent[k] += 1
            if day >= since["last_30_days"]:
                recent_users.add(uid)
        u = per_user[uid]
        u["messages"] += 1
        u["days"].add(day)
        if u["first_seen"] is None or ts < u["first_seen"]:
            u["first_seen"] = ts
        if u["last_seen"] is None or ts > u["last_seen"]:
            u["last_seen"] = ts
        day_users[day].add(uid)
        day_msgs[day] += 1
        total += 1

    # Also include registered users who have not used the bot yet
    # (they appear with 0 messages and an empty "ultimo accesso").
    for uid in names:
        _ = per_user[uid]  # defaultdict creates the entry at zero if absent

    users_out = [
        {
            "uid": uid,
            "name": names.get(uid, uid),
            "messages": u["messages"],
            "active_days": len(u["days"]),
            "first_seen": u["first_seen"],
            "last_seen": u["last_seen"],
            **({"test": True} if uid in tests else {}),
        }
        for uid, u in per_user.items()
    ]
    # sort by messages (desc) and, on ties, by name
    users_out.sort(key=lambda x: (-x["messages"], (x["name"] or "").lower()))

    active = sum(1 for u in per_user.values() if u["messages"] > 0)

    daily = [
        {"day": d, "users": len(day_users[d]), "messages": day_msgs[d]}
        for d in sorted(day_users)
    ]

    return {
        "total_messages": total,
        "total_users": len(per_user),
        "total_registered": len(names),
        "total_active": active,
        "users": users_out,
        "daily": daily[-30:],
        "recent": {**recent, "users_30_days": len(recent_users)},
        "test_messages": test_messages,
    }


@app.get("/usage/messages")
async def usage_messages(limit: int = 300, offset: int = 0, retrieved: bool = True,
                         since: str | None = None, _: None = Security(require_admin)):
    """Log of the messages typed by users (text + timestamp + user) with the
    answer given by Zautte — admin only.

    Reads data/usage.jsonl resolving names from data/users.json and matches by
    `rid` the answer and sources from data/answers.jsonl (since 07/10/2026; before
    that `a` is missing). Older entries (recorded before the question text
    was introduced) are ignored.

    Since 0.64.0 the log also carries the fixed replies a user was shown in place of an answer
    (data/notices.jsonl): `notice` is the kind (`blocked`, `maintenance`, `daily_limit`, `busy`,
    `error`), `notice_text` the sentence in Italian, `notice_by_widget` says that the sentence is
    written by the widget, in the language of the user. A refused question (`blocked`) has an
    empty `q`: its text is never recorded.

    Most recent first: `offset` skips that many messages, so a page reads the next
    `limit` ones. `retrieved=false` leaves out the passages given to the model (about
    half of the payload), which the panel never shows.

    `latest` is the timestamp of the most recent message (server clock). With `since`
    (a timestamp, usually a previous `latest`) the answer also carries `new`: how many
    messages arrived after it, test accounts left out (since 0.17.0: the badge on the
    Messages tab of the restricted area, read with `limit=0`). Messages of the test
    accounts carry `test: true` (since 0.18.0: the panel does not highlight them as new).

    Since 0.19.0 the answer also carries `seen` (the mark of the last look at the log) and
    `fresh` (keys `rid|ts|uid` of the messages still highlighted as new), kept on the server
    in data/messages_seen.json so every device of the administrator sees the same marks;
    without `since`, `new` is counted against the stored mark (none → no `new`).
    """
    usage_file = _DATA_DIR / "usage.jsonl"
    answers_file = _DATA_DIR / "answers.jsonl"
    names = _load_user_names()

    entries = await asyncio.to_thread(_read_jsonl, usage_file) if usage_file.exists() else []
    answers = (await asyncio.to_thread(_read_jsonl, answers_file)
               if answers_file.exists() else [])
    by_rid = {a.get("rid"): a for a in answers if a.get("rid")}
    # Since 0.64.0: the fixed replies shown in place of an answer (api/notices.py)
    notices_file = _DATA_DIR / "notices.jsonl"
    notice_rows = (await asyncio.to_thread(_read_jsonl, notices_file)
                   if notices_file.exists() else [])
    notice_by_rid = {n.get("rid"): n for n in notice_rows if n.get("rid")}
    tests = _test_uids()
    msgs: list[dict] = []
    logged_rids: set[str] = set()
    for e in entries:
        if "q" not in e:  # old entries without the question text
            continue
        uid = e.get("uid", "")
        m = {
            "ts": e.get("ts", ""),
            "uid": uid,
            "name": names.get(uid, uid),
            "q": e.get("q", ""),
            "lang": e.get("lang"),
            "response_ms": e.get("response_ms"),
            "rid": e.get("rid", ""),
        }
        if uid in tests:  # since 0.18.0: the panel highlights the new messages, the test accounts left out
            m["test"] = True
        a = by_rid.get(e.get("rid"))
        if a:
            m["a"] = a.get("a", "")
            m["sources"] = a.get("sources", [])
            if retrieved and "retrieved" in a:   # since 0.10.8: every passage given to the model, not only the cited ones
                m["retrieved"] = a["retrieved"]
            if a.get("partial"):
                m["partial"] = True
        n = notice_by_rid.get(e.get("rid"))
        if n:   # the answer stopped with a fixed sentence (maintenance, error)
            m.update(notices.message(n))
            logged_rids.add(e["rid"])
        msgs.append(m)

    extra = [n for n in notice_rows if n.get("rid") not in logged_rids]
    for n in extra:   # a question that got no answer at all: refused, over the limit, ...
        uid = n.get("uid", "")
        m = {"ts": n.get("ts", ""), "uid": uid, "name": names.get(uid, uid), "q": n.get("q", ""),
             "lang": None, "response_ms": None, "rid": n.get("rid", ""), **notices.message(n)}
        if uid in tests:
            m["test"] = True
        msgs.append(m)
    if extra:   # each file is in order of time: put the two together (stable for equal times)
        floor = datetime.datetime.min.replace(tzinfo=datetime.UTC)
        msgs.sort(key=lambda m: _parse_ts(m["ts"]) or floor)

    total = len(msgs)
    msgs.reverse()  # most recent first
    start = max(offset, 0)
    state = await asyncio.to_thread(_read_msg_state)
    # only the highlighted messages still in the log: a question deleted on request (forget) or by
    # the retention periods (purge_logs) must not stay counted as «to read» with nothing to click
    present = {_msg_key(m) for m in msgs}
    result = {"messages": msgs[start:start + max(limit, 0)], "total": total,
              "latest": msgs[0]["ts"] if msgs else "",
              "seen": state["seen"], "fresh": [k for k in state["fresh"] if k in present]}
    if since is None and state["seen"]:
        since = state["seen"]
    if since is not None:
        mark = _parse_ts(since)
        result["new"] = sum(1 for m in msgs if m["uid"] not in tests
                            and (t := _parse_ts(m["ts"])) is not None and (mark is None or t > mark))
    return result


# Since 0.19.0: the mark of the last look at the log and the messages still highlighted as new
# live on the server (data/messages_seen.json), not in the browser: the administrator opens the
# restricted area from several devices and a message read on one is read on all of them.
_MSG_FRESH_MAX = 300


def _msg_key(m: dict) -> str:
    """Key of a message in the log, the same the panel builds: `rid|ts|uid`."""
    return "|".join((m.get("rid") or "", m.get("ts") or "", m.get("uid") or ""))


def _read_msg_state() -> dict:
    f = _DATA_DIR / "messages_seen.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        seen = d.get("seen") or ""
        fresh = [k for k in d.get("fresh") or [] if isinstance(k, str)]
    except (OSError, ValueError, AttributeError):
        seen, fresh = "", []
    return {"seen": seen if isinstance(seen, str) else "", "fresh": fresh}


def _write_msg_state(state: dict) -> None:
    f = _DATA_DIR / "messages_seen.json"
    state["fresh"] = state["fresh"][-_MSG_FRESH_MAX:]
    write_text_atomic(f, json.dumps(state, ensure_ascii=False))


def _mark_messages_seen(ts: str) -> dict:
    """Moves the mark forward to `ts`; the messages (not of test accounts) arrived after the
    previous mark become `fresh`. The first mark highlights nothing: no backlog."""
    f = _DATA_DIR / "messages_seen.json"
    new_mark = _parse_ts(ts)
    if new_mark is None:
        raise HTTPException(status_code=400, detail="Timestamp non valido")
    with file_lock(f):
        state = _read_msg_state()
        old_mark = _parse_ts(state["seen"]) if state["seen"] else None
        if old_mark is not None and new_mark <= old_mark:
            return state
        if old_mark is not None:
            usage_file = _DATA_DIR / "usage.jsonl"
            entries = _read_jsonl(usage_file) if usage_file.exists() else []
            tests = _test_uids()
            have = set(state["fresh"])
            for e in entries:
                if "q" not in e or e.get("uid", "") in tests:
                    continue
                t = _parse_ts(e.get("ts", ""))
                if t is None or t <= old_mark or t > new_mark:
                    continue
                k = _msg_key(e)
                if k not in have:
                    state["fresh"].append(k)
                    have.add(k)
        state["seen"] = ts.strip()
        _write_msg_state(state)
        return state


def _forget_fresh_message(key: str) -> dict:
    f = _DATA_DIR / "messages_seen.json"
    with file_lock(f):
        state = _read_msg_state()
        if key in state["fresh"]:
            state["fresh"] = [k for k in state["fresh"] if k != key]
            _write_msg_state(state)
        return state


@app.get("/shadow")
async def shadow_answers(limit: int = 50, offset: int = 0, _: None = Security(require_admin)):
    """Comparison of the model in service with the one under comparison (SHADOW_OPENAI,
    api/shadow.py) — admin only.

    `items`: the questions that have a shadow answer, most recent first (`offset`, `limit`),
    each with the user's name, the question, the answer the user received (`primary`) and the
    answer of the other model (`shadow`), with first-token and total times in milliseconds;
    the shadow one also has tokens, cost and, if the call failed, `error`. `summary`: how many
    comparisons, how many failed, the median times of the two over the questions timed for
    both, how often the shadow model was faster, its total cost, whether the feature is on.
    """
    from api.datalog import ANSWERS_FILE, SHADOW_FILE, USAGE_FILE

    def read():
        return shadow.comparisons(_read_jsonl(SHADOW_FILE), _read_jsonl(USAGE_FILE),
                                  _read_jsonl(ANSWERS_FILE), _load_user_names(),
                                  limit=min(max(limit, 0), 200), offset=max(offset, 0))

    return await asyncio.to_thread(read)


@app.post("/usage/messages/seen")
async def usage_messages_seen(req: MessagesSeenRequest, _: None = Security(require_admin)):
    """The log has been looked at up to `ts` (the `latest` of GET /usage/messages) — admin
    only, since 0.19.0. Returns the mark and the keys of the messages still to open."""
    return await asyncio.to_thread(_mark_messages_seen, req.ts)


@app.post("/usage/messages/opened")
async def usage_message_opened(req: MessageOpenedRequest, _: None = Security(require_admin)):
    """A highlighted message has been opened: it is no longer new on any device — admin
    only, since 0.19.0. Returns the keys still to open."""
    state = await asyncio.to_thread(_forget_fresh_message, req.key)
    return {"fresh": state["fresh"]}


def _parse_ts(value: str) -> datetime.datetime | None:
    """ISO timestamp → aware datetime (naive ones count as UTC); None if unreadable."""
    try:
        t = datetime.datetime.fromisoformat(str(value).strip())
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=datetime.UTC)


@app.post("/usage/forget")
async def usage_forget(req: ForgetRequest, _: None = Security(require_admin)):
    """Deletes the chosen questions on request — admin only.

    Selection: `rids`, or `uid` with `last` (the last N), `all` (all of them, with
    their feedback) or `ts` (exact timestamps of the usage.jsonl entries).
    Removes the entries from usage.jsonl, answers.jsonl, notices.jsonl, gaps.jsonl, feedback.jsonl and
    the «risolto» marks, then from the process memory: counter of the most
    frequent questions (ends up in stats.json) and answer cache. The API log
    contains only the identifier, not the text. With `dry_run` it only returns
    what would be removed. Assumes a single process (api/serve.py): with several
    workers the others' memory would stay as is until restart.
    """
    if not req.rids and not (req.uid and (req.last or req.all or req.ts)):
        raise HTTPException(status_code=400, detail="Indicare rids oppure uid con last, all o ts")
    # In a worker thread: rewriting the files takes their locks, and the event loop must never wait
    # on a lock (the appends of this process take the same locks and simply wait their turn; lines
    # written meanwhile by another process are recovered by rewrite_jsonl).
    from api.datalog import answer_owner
    if req.uid:
        owners = {req.uid}
    else:
        owners = await asyncio.to_thread(lambda: {answer_owner(r) for r in req.rids} - {None})
    result = await asyncio.to_thread(forget, rids=req.rids, uid=req.uid, last=req.last,
                                     every=req.all, ts=req.ts, dry_run=req.dry_run)
    memory = 0
    if not req.dry_run:
        memory = forget_queries([q["q"] for q in result["questions"]])
        for owner in owners:   # the questions may still be in the conversations of their authors
            conversations.forget(owner)
        if req.uid and req.all:   # every question of the user: their usage records go too
            memory += forget_usage_of({req.uid})
        log.info("Deletion on request: questions %d, usage entries removed %d, answers %d, "
                 "fixed replies %d, gaps %d, feedback %d, from memory %d", len(result["questions"]),
                 result["usage"], result["answers"], result["notices"], result["gaps"],
                 result["feedback"], memory)
    return {**result, "memory": memory, "dry_run": req.dry_run}


@app.get("/crawl-history")
async def crawl_history(_: None = Security(require_admin)):
    """Crawl and indexing history (latest events from the sync log). Admin only."""
    log_path = Path("/var/log/chatbot-sync.log")
    if not log_path.exists():
        return {"events": [], "current_html": None, "current_pdf": None}

    # Line-by-line reading: memory-efficient on 50MB files,
    # filters in Python without depending on subprocess/grep
    # Old log lines are in Italian and stay in the files for a while: both forms are read
    MARKERS = ("Vector store loaded:", "Vector store caricato:", "Crawl incrementale completato",
               "Incremental crawl completed", "=== Crawl", "[HTML ", "[PDF ")

    lines = await asyncio.to_thread(_grep_lines, log_path, MARKERS)

    ts_re   = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}):\d{2},\d+ \[INFO\] (.+)$")
    html_re = re.compile(r"\[HTML (\d+)/(\d+)\]")
    pdf_re  = re.compile(r"\[PDF (\d+)/(\d+)\]")

    events: list[dict] = []
    last_html: dict | None = None
    last_pdf:  dict | None = None
    last_ts = ""

    for line in lines:
        m = ts_re.match(line)
        if m:
            last_ts = m.group(1)
            msg = m.group(2).strip()
        else:
            msg = line.strip()   # lines without a timestamp (e.g. "=== Crawl ... ===")

        if ("Crawl incrementale completato" in msg or "Incremental crawl completed" in msg
                or "=== Crawl" in msg):
            events.append({"ts": last_ts, "type": "crawl_end",
                           "label": "HTML crawl completed"})
        elif "Vector store loaded:" in msg or "Vector store caricato:" in msg:
            m2 = re.search(r"(\d+) chunk", msg)
            if m2:
                n = int(m2.group(1))
                events.append({"ts": last_ts, "type": "vs_loaded", "chunks": n,
                               "label": f"Vector store: {n:,} chunks"})
        else:
            mh = html_re.search(msg)
            if mh:
                cur, tot = int(mh.group(1)), int(mh.group(2))
                last_html = {"ts": last_ts, "current": cur, "total": tot}
                if cur == tot:
                    events.append({"ts": last_ts, "type": "html_done",
                                   "label": f"HTML: {tot:,} pages completed",
                                   "pages": tot})
                continue
            mp = pdf_re.search(msg)
            if mp:
                cur, tot = int(mp.group(1)), int(mp.group(2))
                last_pdf = {"ts": last_ts, "current": cur, "total": tot}

    # Deduplicate VS events (keep only the chunk count changes)
    seen_chunks: set[int] = set()
    deduped: list[dict] = []
    for e in events:
        if e["type"] == "vs_loaded":
            if e["chunks"] in seen_chunks:
                continue
            seen_chunks.add(e["chunks"])
        deduped.append(e)

    from fastapi.responses import JSONResponse as _JR
    return _JR(
        content={"events": deduped[-20:], "current_html": last_html, "current_pdf": last_pdf},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/chat", response_model=ChatResponse)
async def chat(request: Request, req: ChatRequest,
               user: dict = Security(require_participant)):
    """
    Complete answer to the visitor's question.
    Waits for the whole answer before returning.
    """
    import time as _time
    blocked = _blocked_for_pii(req.question)
    if blocked:
        await _notice(user, "blocked", rid=blocked)
        return {"answer": BLOCK_MESSAGE, "sources": [], "language": "it",
                "rid": blocked, "blocked": True}
    if maintenance.active():
        await _notice(user, "maintenance", req.question)
        raise _maintenance_error()
    try:
        slot = _take_slot(request, user)
    except HTTPException:
        await _notice(user, "busy", req.question)
        raise
    try:
        key = _take_question(request, user)
    except HTTPException:
        llm_gate.release(slot)
        await _notice(user, "daily_limit", req.question, limit=DAILY_QUESTION_LIMIT)
        raise
    rid = _new_rid()
    try:
        # Recognisable personal data masked before the model and the logs
        question = redact(req.question)
        cid, history = conversations.resolve(user.get("uid", ""), req.cid)
        _t0 = _time.monotonic()
        result = await answer(question, stream=False, history=history,
                              uid=user.get("uid"), rid=rid)
        _lang = result.get("language") if isinstance(result, dict) else None
        await asyncio.to_thread(_log_usage, user.get("uid"), question, _lang,
                                int((_time.monotonic() - _t0) * 1000), rid=rid)
        await asyncio.to_thread(_log_answer, user.get("uid"), rid, result.get("answer", ""),
                                result.get("sources"), retrieved=result.get("retrieved"))
        conversations.add_turn(user.get("uid", ""), cid, question, result.get("answer", ""))
        return {**{k: v for k, v in result.items() if k != "retrieved"}, "rid": rid, "cid": cid}
    except ValueError as e:
        quota.give_back(key)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        quota.give_back(key)
        reason = maintenance.classify(e)
        if reason:
            maintenance.activate(reason, e)
            await _notice(user, "maintenance", req.question, rid=rid)
            raise _maintenance_error() from e
        log.exception("Error in /chat")
        await _notice(user, "error", req.question, rid=rid)
        raise HTTPException(status_code=500, detail="Errore interno del server") from e
    finally:
        llm_gate.release(slot)


@app.post("/chat/stream")
async def chat_stream(request: Request, req: ChatRequest,
                      user: dict = Security(require_participant)):
    """
    Streaming answer via Server-Sent Events (SSE).
    The widget receives tokens as they are generated.

    SSE format:
      data: {"token": "..."}\n\n        → text token
      data: {"sources": [...], "rid": "...", "language": "it"}\n\n  → sources, question identifier, language
      data: {"done": true}\n\n          → end of stream
    """
    blocked = _blocked_for_pii(req.question)
    if blocked:
        await _notice(user, "blocked", rid=blocked)

        async def _blocked_stream():
            yield f"data: {json.dumps({'token': BLOCK_MESSAGE}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'sources': [], 'rid': blocked, 'language': 'it', 'blocked': True})}\n\n"
            yield 'data: {"done": true}\n\n'
        return StreamingResponse(_blocked_stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    if maintenance.active():
        await _notice(user, "maintenance", req.question)
        raise _maintenance_error()
    try:
        slot = _take_slot(request, user)
    except HTTPException:
        await _notice(user, "busy", req.question)
        raise
    try:
        key = _take_question(request, user)
    except HTTPException:
        llm_gate.release(slot)
        await _notice(user, "daily_limit", req.question, limit=DAILY_QUESTION_LIMIT)
        raise
    rid = _new_rid()
    try:
        # Recognisable personal data masked before the model and the logs
        question = redact(req.question)
        cid, history = conversations.resolve(user.get("uid", ""), req.cid)
        generator, sources, language, hosts = await answer(question, stream=True, history=history,
                                                    uid=user.get("uid"), rid=rid)
        await asyncio.to_thread(_log_usage, user.get("uid"), question, language, rid=rid)
    except ValueError as e:
        quota.give_back(key)
        llm_gate.release(slot)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        quota.give_back(key)
        llm_gate.release(slot)
        reason = maintenance.classify(e)
        if reason:
            maintenance.activate(reason, e)
            await _notice(user, "maintenance", req.question, rid=rid)
            raise _maintenance_error() from e
        log.exception("Error in /chat/stream")
        await _notice(user, "error", req.question, rid=rid)
        raise HTTPException(status_code=500, detail="Errore interno del server") from e

    async def event_stream():
        import asyncio as _asyncio

        queue: _asyncio.Queue = _asyncio.Queue()

        parts: list[str] = []   # answer text, for answers.jsonl
        completed = False

        async def _produce():
            nonlocal completed
            try:
                async for token in generator:
                    parts.append(token)
                    await queue.put(("token", token))
                completed = True
                conversations.add_turn(user.get("uid", ""), cid, question, "".join(parts))
                await queue.put(("sources", shown_sources("".join(parts), sources)))
                await queue.put(("done", None))
            except Exception as exc:
                quota.give_back(key)
                reason = maintenance.classify(exc)
                # the sentence the user reads after what was written so far: the question is
                # already in usage.jsonl, the notice joins it by rid. Before the event that ends
                # the stream: the response generator cancels this task right after it.
                await _notice(user, "maintenance" if reason else "error", rid=rid)
                if reason:
                    maintenance.activate(reason, exc)
                    await queue.put(("maintenance", None))
                else:
                    log.warning("Error while streaming the answer", exc_info=True)
                    await queue.put(("error", str(exc)))
            finally:
                llm_gate.release(slot)
                # Even if interrupted (error, user gone): we record
                # what was generated, marked as partial.
                # The response generator cancels this task right after the last event: plain
                # to_thread() work can still be pending then, and a cancelled job never runs.
                text = "".join(parts)
                await to_thread_uncancellable(_log_answer, user.get("uid"), rid, text,
                                              shown_sources(text, sources), partial=not completed,
                                              retrieved=sources)

        task = _asyncio.create_task(_produce())
        try:
            yield f"data: {json.dumps({'link_hosts': hosts})}\n\n"   # before the first token: the widget links only to these
            while True:
                try:
                    kind, value = await _asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue

                if kind == "token":
                    yield f"data: {json.dumps({'token': value}, ensure_ascii=False)}\n\n"
                elif kind == "sources":
                    sources_data = json.dumps(
                        {"sources": value,   # the cited ones, see shown_sources()
                         "rid": rid, "cid": cid, "language": language},
                        ensure_ascii=False,
                    )
                    yield f"data: {sources_data}\n\n"
                    yield 'data: {"done": true}\n\n'
                    break
                elif kind == "done":
                    yield 'data: {"done": true}\n\n'
                    break
                elif kind == "maintenance":
                    # The provider refused at the start of the stream: neutral text, no cause
                    yield f"data: {json.dumps({'error': 'maintenance', 'token': maintenance.MESSAGE_IT}, ensure_ascii=False)}\n\n"
                    yield 'data: {"done": true}\n\n'
                    break
                elif kind == "error":
                    log.error(f"Error while streaming: {value}")
                    yield 'data: {"error": "Errore durante la generazione"}\n\n'
                    yield 'data: {"done": true}\n\n'
                    break
        finally:
            task.cancel()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # important for nginx
        },
    )
