"""The log of the answers records what the user was sent, with no masking: the restricted area
must show the phone number and the address the user was given, not a placeholder. The excerpt
kept with a feedback and the conversation memory are still masked."""
import asyncio
import json

from api import conversations, main, pii

ANSWER = ("Servizio Tributi: tel. 0735 794550 o 331 2607698, tributi@comunesbt.it. "
          "Per i rifiuti: info@picenambiente.it, +39 333 250 2317.")


def _keep_only_the_institution(monkeypatch):
    monkeypatch.setattr(pii, "PII_REDACTION", True)
    monkeypatch.setattr(pii, "PII_KEEP_PHONE_PREFIXES", ["0735794"])
    monkeypatch.setattr(pii, "PII_KEEP_EMAIL_DOMAINS", ["comunesbt.it"])


def test_the_answer_is_recorded_as_it_was_sent(tmp_path, monkeypatch):
    _keep_only_the_institution(monkeypatch)
    monkeypatch.setattr(main, "_DATA_DIR", tmp_path)
    assert pii.redact(ANSWER) != ANSWER   # the masking of the questions would change it
    main._log_answer("u1", "r1", ANSWER, [{"title": "t", "url": "https://example.org"}])
    row = json.loads((tmp_path / "answers.jsonl").read_text(encoding="utf-8"))
    assert row["a"] == ANSWER


def test_the_restricted_area_reads_the_same_text(tmp_path, monkeypatch):
    _keep_only_the_institution(monkeypatch)
    monkeypatch.setattr(main, "_DATA_DIR", tmp_path)
    (tmp_path / "usage.jsonl").write_text(
        json.dumps({"ts": "2026-12-03T10:44:00+01:00", "uid": "u1", "q": "domanda", "rid": "r1"}) + "\n",
        encoding="utf-8")
    main._log_answer("u1", "r1", ANSWER)
    d = asyncio.run(main.usage_messages(_=None, limit=10, offset=0, retrieved=False))
    assert d["messages"][0]["a"] == ANSWER


def test_the_conversation_memory_is_still_masked(monkeypatch):
    _keep_only_the_institution(monkeypatch)
    conversations.add_turn("u-verbatim", "c1", "domanda", ANSWER)
    _, history = conversations.resolve("u-verbatim", "c1")
    conversations.forget("u-verbatim")
    assert "331 2607698" not in history[-1]["content"]
    assert "0735 794550" in history[-1]["content"]
