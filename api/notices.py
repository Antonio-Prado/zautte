"""
Fixed replies shown to a user in place of an answer (data/notices.jsonl, since 0.64.0).

A question can end without an answer of the model: it contained personal data and was refused,
the service was under maintenance, the user had reached the daily limit, another answer was
still being written, or an error stopped it. The user reads a fixed sentence, and whoever
checks the service in the restricted area must see that sentence next to the answers: until
0.64.0 these replies left no trace in the log of the messages.

One line per reply: time, user id, question id (`rid`), `kind` and, for the daily limit, the
limit. The question is recorded, masked like every other question, EXCEPT for a refused one
(`blocked`): that text is never kept, not even masked, as the reply itself tells the user. The
line of a refused question therefore says only that this user was shown the refusal at that
time.

The file is separate from usage.jsonl (the daily counters are rebuilt from its lines: a refusal
is not a question asked) and from answers.jsonl (a vote is given to an answer, not to a notice).
Only for logged-in users, like usage.jsonl. Same expiry as the answers; deletion on request
removes them (api/datalog.py).

The sentences of `maintenance`, `daily_limit`, `busy` and `error` are written by the widget, in the
language of the user (widget/chatbot-widget.js): the Italian text is repeated here to be shown to the
administrator, and a test keeps the two in step.
"""

import logging
import threading
import time
from pathlib import Path

from api import maintenance
from api.datalog import NOTICES_FILE
from api.filelock import file_lock
from api.pii import BLOCK_MESSAGE, redact
from api.safefile import dump_line
from config.settings import now_local

log = logging.getLogger(__name__)

KINDS = ("blocked", "maintenance", "daily_limit", "busy", "error")
# sentence written by the widget, in the language of the user (the server writes the
# maintenance one only when the provider refuses while an answer is being streamed)
WIDGET_KINDS = frozenset({"maintenance", "daily_limit", "busy", "error"})

BUSY_IT = ("Sto ancora rispondendo alla domanda precedente, oppure il servizio è molto richiesto. "
           "Riprova tra qualche istante.")
ERROR_IT = "Si è verificato un errore. Riprova tra qualche istante."

# A client that retries a refused request (a 429 every few seconds) must not fill the file: the
# same question refused again for the same reason adds no line for this many seconds (a refused
# question for personal data is not compared: any other refusal of that user in that time), and
# no user adds more than this many lines a day. Another question is another line.
_REPEAT_SECONDS = 30
_MAX_PER_USER_PER_DAY = 100
_lock = threading.Lock()
_last: dict[tuple[str, str, int], float] = {}
# Lines of the current day only: {ISO day: {uid: lines}}
_by_day: dict[str, dict[str, int]] = {}


def daily_limit_text(limit: int) -> str:
    return f"Hai raggiunto il limite di {f'{limit} domande' if limit > 0 else 'domande'} al giorno. Potrai farne altre da domani."


def text(kind: str, limit: int = 0) -> str:
    """The sentence the user was shown (Italian)."""
    if kind == "blocked":
        return BLOCK_MESSAGE
    if kind == "maintenance":
        return maintenance.MESSAGE_IT
    if kind == "daily_limit":
        return daily_limit_text(limit)
    if kind == "busy":
        return BUSY_IT
    return ERROR_IT


def _allowed(uid: str, kind: str, question: str) -> bool:
    now = time.monotonic()
    day = now_local().date().isoformat()
    with _lock:
        counts = _by_day.get(day)
        if counts is None:
            _by_day.clear()
            counts = _by_day[day] = {}
        key = (uid, kind, 0 if kind == "blocked" else hash(question))   # in memory only
        if now - _last.get(key, -_REPEAT_SECONDS) < _REPEAT_SECONDS:
            return False
        if counts.get(uid, 0) >= _MAX_PER_USER_PER_DAY:
            return False
        if len(_last) > 10000:
            _last.clear()
        _last[key] = now
        counts[uid] = counts.get(uid, 0) + 1
        return True


def record(uid: str | None, rid: str | None, kind: str, question: str = "", limit: int = 0,
           path: Path | None = None) -> None:
    """Records that `uid` was shown the fixed reply `kind`. Never raises: a notice that cannot
    be written must not change what the user receives."""
    if not uid or uid == "anon" or not rid or kind not in KINDS:
        return
    try:
        if not _allowed(uid, kind, question):
            return
        entry: dict = {"ts": now_local().isoformat(timespec="seconds"), "uid": uid, "rid": rid,
                       "kind": kind}
        if kind != "blocked" and question:   # a refused question is never kept
            entry["q"] = redact(question)[:1000]
        if kind == "daily_limit":
            entry["limit"] = int(limit)
        f = path or NOTICES_FILE
        f.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(f), open(f, "a", encoding="utf-8") as fh:
            fh.write(dump_line(entry) + "\n")
    except Exception as exc:  # noqa: BLE001 - see the docstring
        log.warning("Notice not recorded: %s", exc)


def message(entry: dict) -> dict:
    """The fields a notice adds to a message of the restricted area."""
    kind = str(entry.get("kind", ""))
    out = {"notice": kind, "notice_text": text(kind, int(entry.get("limit") or 0))}
    if kind in WIDGET_KINDS:
        out["notice_by_widget"] = True
    return out
