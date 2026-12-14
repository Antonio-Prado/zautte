"""«C'è un incontro più recente sulla DMO?»: the newest news items of the topic are added after the places,
for the questions that ask for the most recent thing only."""
import numpy as np
import pytest

from api import rag
from indexer import vector_store as vs

DMO_2025 = "https://news.example.it/2025/04/01/incontro-dmo-5-aprile/"
DMO_2026_SEP = "https://news.example.it/2026/09/22/dmo-tornano-a-riunirsi/"
DMO_2026_OCT = "https://news.example.it/2026/10/12/incontro-per-far-nascere-la-dmo/"
COUNCIL = "https://news.example.it/2026/10/16/consiglio-torna-a-riunirsi/"
OLD_DMO = "https://news.example.it/2024/12/16/firma-documento-dintenti-dmo/"


def _news(source, title, day, chunk=0):
    return {"source": source, "title": title, "doc_type": "html", "chunk_index": chunk, "origin": "news",
            "category": "notizia", "date": day, "text": f"{title}\n\nNotizia del {day}."}


META = [
    _news(OLD_DMO, "Firmato il documento d'intenti per la DMO", "2024-12-16"),
    _news(DMO_2025, "Sabato 5 aprile nuovo incontro sulla DMO turistica", "2025-04-01"),
    _news(DMO_2026_SEP, "DMO, tornano a riunirsi i protagonisti del progetto", "2026-09-22"),
    _news(DMO_2026_OCT, "Turismo, venerdì 16 ottobre incontro per far nascere la DMO", "2026-10-12"),
    _news(DMO_2026_OCT, "Turismo, venerdì 16 ottobre incontro per far nascere la DMO", "2026-10-12", chunk=1),
    _news(COUNCIL, "Il Consiglio comunale torna a riunirsi sabato 24 ottobre", "2026-10-16"),
    _news("https://www.example.it/it/news/1", "Il Consiglio comunale torna a riunirsi sabato 24 ottobre - Comune di Esempio",
          "2026-10-16"),
    {"source": "https://www.example.it/it/page/turismo", "title": "Turismo e DMO", "doc_type": "html",
     "chunk_index": 0, "category": "servizio", "date": "2026-12-01", "text": "Pagina del turismo."},
]
# e1: the DMO; e2: what the newer DMO items add; e3: the council. The question is closest to the 2025
# meeting (as the search found it); the council item is close to the question, far from that meeting.
_E1, _E2, _E3 = np.eye(3)
VECS = np.array([
    _E1 + 0.2 * _E2,          # 2024 item: on the topic, older than the anchor
    _E1 + 0.3 * _E3,          # 2025 meeting: the anchor
    _E1 + 0.3 * _E2,          # 2026-09
    _E1 + 0.4 * _E2,          # 2026-10 (first passage)
    _E1 + 0.4 * _E2,          # 2026-10 (second passage)
    _E3 + 0.5 * _E1,          # council
    _E3 + 0.5 * _E1,          # the same council item on the main site
    _E1,                      # a service page, not a news item
], dtype=np.float32)
QUESTION = (_E1 + 0.5 * _E3).tolist()


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(vs, "_metadata", META)
    monkeypatch.setattr(vs, "_embeddings", VECS / np.linalg.norm(VECS, axis=1, keepdims=True))
    monkeypatch.setattr(vs, "_ids", [str(i) for i in range(len(META))])
    for name in ("_versions", "_grants", "_source_rows", "_pdf_title_count", "_news", "_copy_of"):
        monkeypatch.setattr(vs, name, None)
    monkeypatch.setattr(vs, "_LATEST_TOPIC", 0.85)
    monkeypatch.setattr(vs, "_LATEST_QUERY", 0.5)
    monkeypatch.setattr(vs, "_LATEST_ANCHOR", 0.5)
    yield


def chosen(*rows):
    return [{**META[i], "score": 0.7} for i in rows]


def test_the_newest_items_of_the_topic_come_newest_first(store):
    found = vs.latest_news(QUESTION, chosen(1), limit=2)
    assert [c["source"] for c in found] == [DMO_2026_OCT, DMO_2026_SEP]
    assert found[0]["date"] == "2026-10-12" and found[0]["text"].startswith("Turismo, venerdì 16 ottobre")


def test_a_newer_item_on_another_topic_is_left_out(store):
    sources = [c["source"] for c in vs.latest_news(QUESTION, chosen(1), limit=5)]
    assert COUNCIL not in sources and "https://www.example.it/it/news/1" not in sources


def test_items_already_chosen_count_but_are_not_repeated(store):
    assert [c["source"] for c in vs.latest_news(QUESTION, chosen(1, 3), limit=2)] == [DMO_2026_SEP]
    assert vs.latest_news(QUESTION, chosen(1, 2, 3), limit=2) == []


def test_items_older_than_the_anchor_are_not_added(store):
    assert vs.latest_news(QUESTION, chosen(1, 2, 3), limit=5) == []      # the 2024 item is older than the anchor


def test_no_topic_when_nothing_is_close_enough(store, monkeypatch):
    monkeypatch.setattr(vs, "_LATEST_ANCHOR", 0.99)
    assert vs.latest_news(QUESTION, [], limit=2) == []


def test_the_same_item_on_the_main_site_counts_once(store, monkeypatch):
    # the council items are the topic when the question is about the council
    question = (_E3 + 0.5 * _E1).tolist()
    assert len(vs.latest_news(question, [], limit=2)) == 1               # one of the two copies
    assert vs.latest_news(question, chosen(5), limit=2) == []


@pytest.mark.parametrize("question, asks", [
    ("C'è un incontro più recente sulla DMO?", True),
    ("Qual è l'ultima allerta meteo?", True),
    ("Ci sono novità sui lavori del lungomare?", True),
    ("A che punto è il progetto della ciclabile?", True),
    ("What is the latest news about the DMO?", True),
    ("Come si rinnova la carta d'identità?", False),
    ("Cosa è la DMO?", False),
])
def test_only_questions_that_ask_for_the_most_recent_thing(question, asks):
    assert bool(rag._RECENT_RE.search(question)) is asks


def test_retrieve_context_adds_them_after_the_places(store, monkeypatch):
    monkeypatch.setattr(rag, "embed_query", lambda q: QUESTION)
    monkeypatch.setattr(rag, "hybrid_search", lambda *a, **k: [{**META[1], "score": 0.8}])
    monkeypatch.setattr(rag, "_inject_known_facts", lambda q: [])
    for name in ("attachment_passages", "document_passages", "latest_version_passages"):
        monkeypatch.setattr(rag, name, lambda *a, **k: [])
    monkeypatch.setattr(rag, "act_labels", lambda sources: {})
    monkeypatch.setattr(rag, "news_followups", lambda chosen: {})
    recent = rag.retrieve_context("C'è un incontro più recente sulla DMO?")
    assert [c["source"] for c in recent] == [DMO_2025, DMO_2026_OCT, DMO_2026_SEP]
    plain = rag.retrieve_context("Cosa è la DMO?")
    assert [c["source"] for c in plain] == [DMO_2025]
