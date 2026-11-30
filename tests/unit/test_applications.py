import json
from urllib.parse import urlsplit

import pytest

from api import applications as apps
from api import auth, datalog


@pytest.fixture
def files(tmp_path, monkeypatch):
    a = tmp_path / "applications.jsonl"
    u = tmp_path / "users.json"
    monkeypatch.setattr(apps, "APPLICATIONS_FILE", a)
    monkeypatch.setattr(datalog, "APPLICATIONS_FILE", a)
    monkeypatch.setattr(apps, "USERS_FILE", u)
    monkeypatch.setattr(auth, "USERS_FILE", u)
    monkeypatch.setattr(auth, "AUTH_SECRET", "s" * 32)
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth, "PUBLIC_BASE_URL", "https://bot.example.org")
    u.write_text("[]", encoding="utf-8")
    return a, u


def _req(**over):
    base = {"name": "Mario Rossi", "email": "Mario.Rossi@example.org", "age": 40, "district": "Centro",
            "usage": "sportello", "adult": True, "notice_read": True, "website": ""}
    return apps.ApplyRequest(**{**base, **over})


def test_validation_refuses_robots_and_half_declarations():
    assert apps.validate(_req()) is None
    assert apps.validate(_req(website="http://spam")) == "spam"
    assert apps.validate(_req(notice_read=False))
    assert apps.validate(_req(email="not-an-email"))


def test_store_and_accept_create_the_account_once(files):
    a, u = files
    entry, why = apps.store(_req())
    assert why is None and entry["email"] == "mario.rossi@example.org" and entry["status"] == "new"
    assert [json.loads(ln) for ln in a.read_text().split("\n") if ln.strip()] == [entry]

    user, link = apps.accept(entry["id"])
    assert user["email"] == "mario.rossi@example.org" and urlsplit(link).netloc == "bot.example.org"
    assert json.loads(u.read_text())[0]["email"] == "mario.rossi@example.org"
    apps.mark(entry["id"], "accepted")
    assert apps.list_all()[0]["status"] == "accepted"
    with pytest.raises(ValueError):
        apps.accept(entry["id"])   # already accepted
    # a row of the same email written before the duplicates were refused (30/11/2026)
    with a.open("a", encoding="utf-8") as f:
        f.write(json.dumps({**entry, "id": "old000000001", "status": "new"}) + "\n")
    with pytest.raises(ValueError):
        apps.accept("old000000001")   # the email already has an account


def _rows(a):
    return [json.loads(ln) for ln in a.read_text().split("\n") if ln.strip()]


def test_the_same_email_waits_once(files):
    """A citizen sent the same form twice in five minutes (30/11/2026): one row only."""
    a, _ = files
    first, _ = apps.store(_req())
    entry, why = apps.store(_req(email="  MARIO.rossi@Example.org ", district="Mare"))
    assert entry is None and why == f"pending {first['id']}"
    assert _rows(a) == [first]


def test_an_email_with_an_account_is_not_recorded_again(files):
    a, u = files
    u.write_text(json.dumps([{"id": "x", "name": "Mario Rossi", "email": "Mario.Rossi@example.org"}]))
    assert apps.store(_req()) == (None, "account")
    assert not a.exists() or _rows(a) == []


def test_after_a_rejection_the_person_can_apply_again(files):
    a, _ = files
    first, _ = apps.store(_req())
    apps.mark(first["id"], "rejected")
    second, why = apps.store(_req())
    assert why is None and second["id"] != first["id"]
    assert [r["status"] for r in _rows(a)] == ["rejected", "new"]
    assert apps.store(_req()) == (None, f"pending {second['id']}")


def test_accepted_application_whose_account_was_removed_can_apply_again(files):
    """Invitations that expired unused: the account is removed, the person may apply again."""
    _, u = files
    first, _ = apps.store(_req())
    apps.accept(first["id"])
    apps.mark(first["id"], "accepted")
    u.write_text("[]", encoding="utf-8")
    second, why = apps.store(_req())
    assert why is None and second["status"] == "new"


def test_age_below_18_is_refused_by_the_model():
    with pytest.raises(ValueError):
        _req(age=17)


def test_apply_answers_the_same_and_notifies_once(files, monkeypatch):
    from fastapi.testclient import TestClient

    from api import main
    from config import settings
    monkeypatch.setattr(settings, "APPLY_ENABLED", True)
    main.limiter.reset()
    sent = []
    monkeypatch.setattr(main, "_notify_application", lambda entry: sent.append(entry["id"]))
    body = _req().model_dump()
    client = TestClient(main.app)
    assert client.post("/apply", json=body).json() == {"ok": True}
    assert client.post("/apply", json=body).json() == {"ok": True}
    assert len(apps.list_all()) == 1 and sent == [apps.list_all()[0]["id"]]


def test_apply_answers_the_same_to_an_email_with_an_account(files, monkeypatch):
    from fastapi.testclient import TestClient

    from api import main
    from config import settings
    _, u = files
    u.write_text(json.dumps([{"id": "x", "name": "Mario Rossi", "email": "mario.rossi@example.org"}]))
    monkeypatch.setattr(settings, "APPLY_ENABLED", True)
    main.limiter.reset()
    sent = []
    monkeypatch.setattr(main, "_notify_application", lambda entry: sent.append(entry["id"]))
    assert TestClient(main.app).post("/apply", json=_req().model_dump()).json() == {"ok": True}
    assert apps.list_all() == [] and sent == []
