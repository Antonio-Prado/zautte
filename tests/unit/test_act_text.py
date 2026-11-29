"""An act named by number whose text is asked for («dammi il testo completo della delibera n. 121
del 2026») is given from its beginning, not by its first passage only: _with_act_texts and
retrieve_context (api/rag.py)."""
import numpy as np
import pytest

from api import rag
from indexer import vector_store as vs

PORTAL = "https://example.org/?page_id=36046"
CARD = f"{PORTAL}&voceamt=49&dettaglio=176265"
REGISTER = "https://example.org/?page_id=808#atto-2026-121"
TITLE = "APPROVAZIONE VERBALI SEDUTA PRECEDENTE DEL 26/09/2026"


def _passage(index, body):
    return {"source": CARD, "title": TITLE, "doc_type": "pdf" if index else "html", "origin": "amt",
            "chunk_index": index, "text": f"{TITLE}\n\n{body}"}


META = [
    _passage(0, "Sezione Provvedimenti organi indirizzo-politico. Numero: 121; Data: 06/11/2026; "
                "Tipo Documento: Delibere. Allegati: DELIBERA_N_121.pdf; Consiglio del 26-09-2026.pdf."),
    _passage(1, "ORIGINALE DI Deliberazione del Consiglio Comunale N. 121 Data 06/11/2026. Oggetto: "
                "APPROVAZIONE VERBALI SEDUTA PRECEDENTE DEL 26/09/2026"),
    _passage(2, "Punto 4 ODG: interrogazione sulla lettera FISI del 16 luglio 2026."),
    _passage(3, "Certificato di pubblicazione: affissa all'albo dal 27/11/2026 al 12/12/2026."),
    {"source": REGISTER, "title": f"Delibera di Consiglio comunale n. 121 del 06/11/2026: {TITLE}",
     "doc_type": "html", "origin": "acts", "chunk_index": 0,
     "text": f"Delibera di Consiglio comunale n. 121 del 06/11/2026: {TITLE}\n\nOggetto: {TITLE}."},
]


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(vs, "_metadata", META)
    monkeypatch.setattr(vs, "_embeddings", np.zeros((len(META), 3), dtype=np.float32))
    monkeypatch.setattr(vs, "_ids", [str(i) for i in range(len(META))])
    for name in ("_acts_index", "_source_rows", "_source_keys", "_copy_of", "_pdf_title_count"):
        monkeypatch.setattr(vs, name, None)
    monkeypatch.setattr(rag, "_KNOWN_FACTS", [])
    monkeypatch.setattr(rag, "_dynamic_known_facts", list)
    monkeypatch.setattr(rag, "embed_query", lambda text: [1.0, 0.0, 0.0])
    monkeypatch.setattr(rag, "hybrid_search", lambda vec, text, **kw: [])
    monkeypatch.setattr(rag, "ATTACHMENT_PASSAGES", 0)
    monkeypatch.setattr(rag, "DOCUMENT_PASSAGES", 0)
    yield


@pytest.mark.parametrize("query", [
    "Dammi il testo completo della delibera n. 121 del 06/11/2026",
    "Di cosa parla la delibera n. 121 del 2026?",
    "Cosa dice la delibera di consiglio n. 121 del 2026?",
])
def test_the_text_of_an_act_asked_for_is_given_from_its_beginning(store, query):
    chunks = rag.retrieve_context(query)
    card = next(c for c in chunks if c["source"] == CARD)
    assert chunks[0] is card                      # first, before the known facts
    assert card["known"] is True
    assert card["text"].startswith("(Testo dell'atto chiesto nella domanda.)\n" + TITLE)
    for words in ("Allegati: DELIBERA_N_121.pdf", "ORIGINALE DI Deliberazione", "lettera FISI", "Certificato di pubblicazione"):
        assert words in card["text"]
    assert [c["source"] for c in chunks].count(CARD) == 1


def test_a_long_act_is_given_from_its_beginning_and_said_partial(store, monkeypatch):
    monkeypatch.setattr(rag, "LINKED_DOCUMENT_CHARS", 400)   # all to the card: the register keeps its passage
    [card] = [c for c in rag.retrieve_context("testo integrale della delibera n. 121 del 2026") if c["source"] == CARD]
    assert card["text"].startswith("(Testo dell'atto chiesto nella domanda: è lungo, qui c'è solo la parte iniziale")
    assert "ORIGINALE DI Deliberazione" in card["text"] and "Certificato di pubblicazione" not in card["text"]


def test_an_act_only_named_keeps_its_first_passage(store):
    chunks = rag.retrieve_context("La delibera n. 121 del 2026 è stata pubblicata?")
    card = next(c for c in chunks if c["source"] == CARD)
    assert card["text"] == META[0]["text"]


def test_of_a_long_act_also_the_passage_closest_to_the_question(store, monkeypatch):
    vectors = np.zeros((len(META), 3), dtype=np.float32)
    vectors[:, 2] = 1.0
    vectors[2] = [1.0, 0.0, 0.0]                  # the minutes of point 4: closest to the question
    monkeypatch.setattr(vs, "_embeddings", vectors)
    monkeypatch.setattr(rag, "LINKED_DOCUMENT_CHARS", 400)
    monkeypatch.setattr(rag, "DOCUMENT_PASSAGES", 2)
    chunks = rag.retrieve_context("Cosa dice la delibera n. 121 del 2026 sulla lettera FISI?")
    texts = [c["text"] for c in chunks if c["source"] == CARD]
    assert len(texts) == 2
    assert texts[0].startswith("(Testo dell'atto chiesto nella domanda: è lungo") and "lettera FISI" not in texts[0]
    assert texts[1] == META[2]["text"]
    # given once when the beginning already has it
    monkeypatch.setattr(rag, "LINKED_DOCUMENT_CHARS", 40000)
    chunks = rag.retrieve_context("Cosa dice la delibera n. 121 del 2026 sulla lettera FISI?")
    assert [c["source"] for c in chunks].count(CARD) == 1


def test_the_search_keeps_the_passages_of_an_act_named_by_number_it_does_not_give(store, monkeypatch):
    found = [{**META[2], "score": 0.7}, {**META[0], "score": 0.6}]
    monkeypatch.setattr(rag, "hybrid_search", lambda vec, text, **kw: [dict(c) for c in found])
    chunks = rag.retrieve_context("Sei certo che la delibera n. 121 del 2026 parli di scioperi?")
    texts = [c["text"] for c in chunks if c["source"] == CARD]
    assert texts == [META[0]["text"], META[2]["text"]]   # the first passage once, the minutes from the search


def test_known_facts_filling_the_places_do_not_cut_the_act_off(store, monkeypatch):
    facts = [{"text": f"Fatto {i}", "source": f"https://example.org/fatto-{i}", "title": f"Fatto {i}",
              "score": 1.0, "admin": True} for i in range(7)]
    monkeypatch.setattr(rag, "_inject_known_facts", lambda q: [dict(f) for f in facts])
    monkeypatch.setattr(rag, "hybrid_search", lambda vec, text, **kw: [{**META[2], "score": 0.7}])
    # the text asked for: first, before the facts
    chunks = rag.retrieve_context("Dammi il testo completo della delibera di Consiglio n. 121 del 2026", top_k=7)
    assert chunks[0]["source"] == CARD and chunks[0]["text"].startswith("(Testo dell'atto")
    # only named: the passage the search found in it comes after the places, not cut
    chunks = rag.retrieve_context("Sei certo che la delibera n. 121 del 2026 parli di scioperi?", top_k=7)
    assert META[2]["text"] in [c["text"] for c in chunks]
