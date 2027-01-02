"""The fixed replies a user is shown in place of an answer (refused for personal data,
maintenance, daily limit, busy, error) are recorded in data/notices.jsonl and shown in the log
of the messages of the restricted area. The text of a refused question is never kept."""
import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException

from api import datalog, main, maintenance, notices, pii, quota

ROOT = Path(__file__).resolve().parents[2]
PERSONAL = "Mi chiamo Mario Rossi, il mio codice fiscale è RSSMRA80A01H501Z: quanto pago di TARI?"


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_DATA_DIR", tmp_path)
    # every file the deletion on request rewrites: never those of the checkout
    for name, file in (("USAGE_FILE", "usage.jsonl"), ("ANSWERS_FILE", "answers.jsonl"),
                       ("SHADOW_FILE", "shadow.jsonl"), ("NOTICES_FILE", "notices.jsonl"),
                       ("GAPS_FILE", "gaps.jsonl"), ("FEEDBACK_FILE", "feedback.jsonl"),
                       ("RESOLVED_FILE", "resolved_negative.json")):
        monkeypatch.setattr(datalog, name, tmp_path / file)
    monkeypatch.setattr(pii, "PII_BLOCK", True)
    monkeypatch.setattr(pii, "PII_REDACTION", True)
    notices._last.clear()
    notices._by_day.clear()
    return tmp_path


def _rows(tmp_path):
    f = tmp_path / "notices.jsonl"
    return [json.loads(ln) for ln in f.read_text(encoding="utf-8").split("\n") if ln.strip()] if f.exists() else []


def _messages(**kw):
    return asyncio.run(main.usage_messages(_=None, limit=50, offset=0, retrieved=False, **kw))


def _chat(question, user=None):
    req = main.ChatRequest(question=question)
    return asyncio.run(main.chat(request=None, req=req, user=user or {"uid": "u1", "name": "Uno"}))


def test_a_refused_question_leaves_the_reply_and_not_a_word_of_the_question(data):
    res = _chat(PERSONAL)
    assert res["blocked"] and res["answer"] == pii.BLOCK_MESSAGE
    (row,) = _rows(data)
    assert row["kind"] == "blocked" and row["uid"] == "u1" and row["rid"] == res["rid"]
    assert set(row) == {"ts", "uid", "rid", "kind"}
    raw = (data / "notices.jsonl").read_text(encoding="utf-8")
    for word in ("Mario", "Rossi", "RSSMRA80A01H501Z", "TARI", "codice fiscale"):
        assert word not in raw
    assert not (data / "usage.jsonl").exists() and not (data / "answers.jsonl").exists()

    (m,) = _messages()["messages"]
    assert m["notice"] == "blocked" and m["notice_text"] == pii.BLOCK_MESSAGE
    assert m["q"] == "" and "a" not in m and "notice_by_widget" not in m


def test_maintenance_records_the_question_and_the_sentence(data, monkeypatch):
    monkeypatch.setattr(maintenance, "active", lambda: True)
    with pytest.raises(HTTPException) as exc:
        _chat("Come pago la TARI?")
    assert exc.value.status_code == 503
    (row,) = _rows(data)
    assert row["kind"] == "maintenance" and row["q"] == "Come pago la TARI?"
    (m,) = _messages()["messages"]
    assert m["notice_text"] == maintenance.MESSAGE_IT and m["q"] == "Come pago la TARI?"
    assert m["notice_by_widget"]


def test_daily_limit_and_busy_are_recorded_with_the_widget_sentence(data, monkeypatch):
    monkeypatch.setattr(maintenance, "active", lambda: False)
    monkeypatch.setattr(main.llm_gate, "acquire", lambda who: "slot")
    monkeypatch.setattr(main.llm_gate, "release", lambda slot: None)
    monkeypatch.setattr(quota, "exempt", lambda user: False)
    monkeypatch.setattr(quota, "key_for", lambda user, client: "uid:u1")
    monkeypatch.setattr(quota, "take", lambda key: False)
    monkeypatch.setattr(main, "client_key", lambda request: "ip")
    monkeypatch.setattr(main, "DAILY_QUESTION_LIMIT", 10)
    with pytest.raises(HTTPException) as exc:
        _chat("Orari dell'anagrafe?")
    assert exc.value.status_code == 429 and exc.value.detail["error"] == "daily_limit"

    monkeypatch.setattr(main.llm_gate, "acquire", lambda who: None)
    with pytest.raises(HTTPException) as exc:
        _chat("E il sabato?")
    assert exc.value.detail["error"] == "busy"

    rows = _rows(data)
    assert [r["kind"] for r in rows] == ["daily_limit", "busy"]
    assert rows[0]["limit"] == 10 and rows[0]["q"] == "Orari dell'anagrafe?"
    msgs = _messages()["messages"]   # most recent first
    assert [m["notice"] for m in msgs] == ["busy", "daily_limit"]
    assert all(m["notice_by_widget"] for m in msgs)
    assert msgs[1]["notice_text"] == "Hai raggiunto il limite di 10 domande al giorno. Potrai farne altre da domani."


def test_a_client_that_retries_does_not_fill_the_file(data):
    for _ in range(5):
        notices.record("u1", "aaaaaaaaaaaa", "busy", "domanda", path=data / "notices.jsonl")
    notices.record("u2", "bbbbbbbbbbbb", "busy", "domanda", path=data / "notices.jsonl")
    notices.record("anon", "cccccccccccc", "busy", "domanda", path=data / "notices.jsonl")
    assert [r["uid"] for r in _rows(data)] == ["u1", "u2"]
    # another question is another line, the same one again is not
    for q in ("seconda domanda", "terza domanda", "terza domanda"):
        notices.record("u1", "dddddddddddd", "daily_limit", q, 10, path=data / "notices.jsonl")
    assert [r["q"] for r in _rows(data) if r["kind"] == "daily_limit"] == ["seconda domanda", "terza domanda"]


def test_the_daily_maximum_per_user_starts_again_the_next_day(data, monkeypatch):
    monkeypatch.setattr(notices, "_MAX_PER_USER_PER_DAY", 2)
    day = datetime(2027, 1, 2, 23, 59)
    monkeypatch.setattr(notices, "now_local", lambda: day)
    assert [notices._allowed("u1", "busy", q) for q in ("a", "b", "c")] == [True, True, False]
    assert notices._allowed("u2", "busy", "a")              # the count is per user
    monkeypatch.setattr(notices, "now_local", lambda: day + timedelta(days=1))
    assert notices._allowed("u1", "busy", "d")
    assert list(notices._by_day) == ["2027-01-03"]          # the day before is forgotten


def test_a_notice_joins_the_question_it_stopped_and_the_others_are_merged_by_time(data):
    (data / "usage.jsonl").write_text("".join(json.dumps(e) + "\n" for e in [
        {"ts": "2026-12-03T10:00:00+01:00", "uid": "u1", "q": "prima", "rid": "r1"},
        {"ts": "2026-12-03T10:10:00+01:00", "uid": "u1", "q": "terza", "rid": "r3"},
    ]), encoding="utf-8")
    (data / "answers.jsonl").write_text(
        json.dumps({"rid": "r3", "a": "testo arrivato fin", "sources": [], "partial": True}) + "\n", encoding="utf-8")
    (data / "notices.jsonl").write_text("".join(json.dumps(e) + "\n" for e in [
        {"ts": "2026-12-03T10:05:00+01:00", "uid": "u2", "rid": "r2", "kind": "blocked"},
        {"ts": "2026-12-03T10:10:05+01:00", "uid": "u1", "rid": "r3", "kind": "error"},
    ]), encoding="utf-8")
    d = _messages()
    assert d["total"] == 3
    assert [m["rid"] for m in d["messages"]] == ["r3", "r2", "r1"]
    stopped = d["messages"][0]
    assert stopped["a"] == "testo arrivato fin" and stopped["partial"] and stopped["notice"] == "error"
    assert stopped["notice_text"] == notices.ERROR_IT
    assert "notice" not in d["messages"][2]


def test_the_daily_counters_do_not_count_a_refusal(data, monkeypatch):
    # quota rebuilds today's counters from usage.jsonl: a notice is not a line of that file
    notices.record("u1", "aaaaaaaaaaaa", "daily_limit", "domanda", 10, path=data / "notices.jsonl")
    notices.record("u1", "bbbbbbbbbbbb", "blocked", path=data / "notices.jsonl")
    assert not (data / "usage.jsonl").exists()
    monkeypatch.setattr(quota, "_USAGE_FILE", data / "usage.jsonl")
    assert quota._load_today("2026-12-03") == {}


def test_deletion_on_request_removes_the_notices(data):
    for uid, rid, kind in (("u1", "aaaaaaaaaaaa", "blocked"), ("u1", "bbbbbbbbbbbb", "maintenance"),
                           ("u2", "cccccccccccc", "blocked")):
        notices.record(uid, rid, kind, "domanda", path=data / "notices.jsonl")
    assert datalog.forget(rids=["bbbbbbbbbbbb"], dry_run=True)["notices"] == 1
    assert len(_rows(data)) == 3
    assert datalog.forget(rids=["bbbbbbbbbbbb"])["notices"] == 1
    assert datalog.forget(uid="u1", every=True)["notices"] == 1
    assert [r["uid"] for r in _rows(data)] == ["u2"]


def test_the_sentences_repeated_here_are_those_of_the_widget():
    widget = (ROOT / "widget" / "chatbot-widget.js").read_text(encoding="utf-8")
    assert f'"{notices.BUSY_IT}"' in widget
    assert f'"{notices.ERROR_IT}"' in widget
    assert f'"{maintenance.MESSAGE_IT}"' in widget
    assert '`Hai raggiunto il limite di ${n > 0 ? n + " domande" : "domande"} al giorno. Potrai farne altre da domani.`' in widget
    assert notices.daily_limit_text(0) == "Hai raggiunto il limite di domande al giorno. Potrai farne altre da domani."


def test_the_streamed_endpoint_records_the_same_notices(data, monkeypatch):
    req = main.ChatRequest(question=PERSONAL)
    asyncio.run(main.chat_stream(request=None, req=req, user={"uid": "u1", "name": "Uno"}))
    monkeypatch.setattr(maintenance, "active", lambda: True)
    with pytest.raises(HTTPException):
        asyncio.run(main.chat_stream(request=None, req=main.ChatRequest(question="Come pago la TARI?"),
                                     user={"uid": "u1", "name": "Uno"}))
    rows = _rows(data)
    assert [r["kind"] for r in rows] == ["blocked", "maintenance"]
    assert "q" not in rows[0] and rows[1]["q"] == "Come pago la TARI?"


def test_an_answer_that_stops_while_streaming_keeps_its_text_and_the_notice(data, monkeypatch):
    async def stops():
        yield "Il Servizio Tributi "
        raise RuntimeError("the provider went away")

    async def fake_answer(question, **kw):
        return stops(), [], "it", []

    monkeypatch.setattr(main, "answer", fake_answer)
    monkeypatch.setattr(maintenance, "active", lambda: False)
    monkeypatch.setattr(maintenance, "classify", lambda exc: None)
    monkeypatch.setattr(main.llm_gate, "acquire", lambda who: "slot")
    monkeypatch.setattr(main.llm_gate, "release", lambda slot: None)
    monkeypatch.setattr(quota, "exempt", lambda user: True)

    async def run():
        res = await main.chat_stream(request=None, req=main.ChatRequest(question="Come pago la TARI?"),
                                     user={"uid": "u1", "name": "Uno"})
        events = [chunk async for chunk in res.body_iterator]
        await asyncio.sleep(0.3)   # the writes go on in their threads after the last event
        return "".join(e if isinstance(e, str) else e.decode() for e in events)

    body = asyncio.run(run())
    assert "Errore durante la generazione" in body
    (row,) = _rows(data)
    assert row["kind"] == "error" and "q" not in row
    (m,) = _messages()["messages"]
    assert m["q"] == "Come pago la TARI?" and m["rid"] == row["rid"]
    assert m["a"] == "Il Servizio Tributi " and m["partial"] and m["notice"] == "error"
