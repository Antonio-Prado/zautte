"""«Prima mi hai detto che l'incontro più recente era a ottobre… menti?»: the pages the previous answers of
the conversation linked are given again after the places, with a note that says where they come from:
cited_links, _cited_documents and retrieve_context (api/rag.py)."""
import asyncio

import numpy as np
import pytest

from api import rag
from indexer import vector_store as vs

OCT = "https://news.example.it/2026/10/12/incontro-per-far-nascere-la-dmo/"
NOV = "https://news.example.it/2025/11/22/il-piceno-accelera-sulla-dmo/"
PAGE = "https://www.example.it/it/page/turismo"


def _passage(source, title, index, body, **more):
    return {"source": source, "title": title, "doc_type": "html", "category": "notizia", "chunk_index": index,
            "text": f"{title}\n\n{body}", **more}


META = [
    _passage(OCT, "Turismo, venerdì 16 ottobre incontro per far nascere la DMO", 0,
             "Notizia del 12 ottobre 2026. Venerdì 16 ottobre 2026 in sala consiliare.", date="2026-10-12"),
    _passage(NOV, "Innovazione: il Piceno accelera sulla DMO", 0, "Notizia del 22 novembre 2025.", date="2025-11-22"),
    _passage(PAGE, "Turismo", 0, "Ufficio turismo.", category="servizio"),
]


@pytest.fixture
def store(monkeypatch):
    vecs = np.ones((len(META), 3), dtype=np.float32)
    monkeypatch.setattr(vs, "_metadata", META)
    monkeypatch.setattr(vs, "_embeddings", vecs / np.linalg.norm(vecs, axis=1, keepdims=True))
    monkeypatch.setattr(vs, "_ids", [str(i) for i in range(len(META))])
    for name in ("_source_rows", "_source_keys", "_copy_of", "_pdf_title_count"):
        monkeypatch.setattr(vs, name, None)
    yield


HISTORY = [
    {"role": "user", "content": "cosa è la DMO? Vedi https://www.example.it/it/page/turismo"},
    {"role": "assistant", "content": f"L'incontro più recente è quello del 16 ottobre 2026.\n\nFonte: {OCT}"},
    {"role": "user", "content": "C'è un incontro più recente?"},
    {"role": "assistant", "content": f"Quello del 21 novembre 2025 ([notizia]({NOV})). Vedi anche {OCT}."},
]


def test_the_links_of_the_answers_latest_answer_first():
    assert rag.cited_links(HISTORY) == [NOV, OCT]          # the user's link is not one of them
    assert rag.cited_links(None) == [] and rag.cited_links([{"role": "assistant", "content": "Nessun link."}]) == []


def test_the_cited_pages_come_with_their_note(store):
    docs = rag._cited_documents([NOV, OCT], [1.0, 1.0, 1.0], [])
    assert [d["source"] for d in docs] == [NOV, OCT]
    assert all(d["text"].startswith("(Pagina indicata con un link in una tua risposta precedente") for d in docs)
    assert "Venerdì 16 ottobre 2026" in docs[1]["text"] and "partial" not in docs[1]


def test_pages_already_chosen_or_not_in_the_index_are_left_out(store, monkeypatch):
    assert rag._cited_documents([NOV, OCT], None, [{"source": NOV}])[0]["source"] == OCT
    assert rag._cited_documents(["https://elsewhere.example.org/x"], None, []) == []
    monkeypatch.setattr(rag, "CITED_DOCUMENTS", 1)
    assert [d["source"] for d in rag._cited_documents([NOV, OCT], None, [])] == [NOV]


def test_retrieve_context_adds_them_at_the_end(store, monkeypatch):
    monkeypatch.setattr(rag, "embed_query", lambda q: [1.0, 1.0, 1.0])
    monkeypatch.setattr(rag, "hybrid_search", lambda *a, **k: [{**META[2], "score": 0.8}])
    monkeypatch.setattr(rag, "_inject_known_facts", lambda q: [])
    for name in ("attachment_passages", "document_passages", "latest_version_passages"):
        monkeypatch.setattr(rag, name, lambda *a, **k: [])
    monkeypatch.setattr(rag, "act_labels", lambda sources: {})
    monkeypatch.setattr(rag, "news_followups", lambda chosen: {})
    chunks = rag.retrieve_context("Come mai hai cambiato risposta?", cited=[NOV, OCT])
    assert [c["source"] for c in chunks] == [PAGE, NOV, OCT]
    assert [c["source"] for c in rag.retrieve_context("Come mai hai cambiato risposta?")] == [PAGE]


def test_answer_passes_the_links_of_the_history(monkeypatch):
    seen = {}

    def fake_retrieve(query, top_k=rag.RETRIEVAL_TOP_K, cited=None):
        seen["cited"] = cited
        return []

    async def same(query, history, uid=None):
        return query

    monkeypatch.setattr(rag, "retrieve_context", fake_retrieve)
    monkeypatch.setattr(rag, "contextualize_query", same)
    monkeypatch.setattr(rag, "_save_stats", lambda: None)
    monkeypatch.setattr(rag, "_log_gap", lambda *a, **k: None)
    asyncio.run(rag.answer("Come mai hai cambiato risposta?", history=HISTORY))
    assert seen["cited"] == [NOV, OCT]
