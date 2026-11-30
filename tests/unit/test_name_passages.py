"""A name the question writes with capitals («Giorgio Vanni») is looked up word for word: the
semantic score of a long passage that names it stays under MIN_SIMILARITY, and the search found
nothing at all (30/11/2026)."""
import numpy as np
import pytest

from api import rag
from indexer import vector_store as vs


@pytest.fixture
def store(monkeypatch):
    rows = [
        (("Programma delle feste.\nESIBIZIONE LIVE DI GIORGIO VANNI\nViale Buozzi – h 15:00\n"
          "Grande parco giochi e live di Giorgio Vanni."), "https://turismo.example.org/natale/", ""),
        ("Il parco giochi del 1° gennaio con esibizione di Giorgio Vanni.", "https://news.example.org/natale", "2026-11-27"),
        ("Il parco giochi del 1° gennaio con esibizione di Giorgio Vanni.", "https://www.example.org/news/natale", ""),
        ("Giorgio Rossi e Mauro Vannini hanno presentato il bilancio.", "https://www.example.org/news/bilancio", ""),
    ]
    # San Benedetto in many documents: a common name, never looked up
    rows += [(f"Evento numero {i} a San Benedetto.", f"https://www.example.org/eventi/{i}", "") for i in range(40)]
    metadata = [{"text": t, "source": s, "title": s, "doc_type": "html", "date": d} for t, s, d in rows]
    emb = np.ones((len(rows), 3), dtype=np.float32) / np.sqrt(3)
    monkeypatch.setattr(vs, "_embeddings", emb)
    monkeypatch.setattr(vs, "_metadata", metadata)
    monkeypatch.setattr(vs, "_ids", [str(i) for i in range(len(rows))])
    monkeypatch.setattr(vs, "_bm25", vs._make_bm25(metadata))
    monkeypatch.setattr(vs, "_bm25_dirty", False)
    monkeypatch.setattr(vs, "_copy_of", None)
    monkeypatch.setattr(vs, "_pdf_title_count", None)


def test_the_passages_with_the_name_word_for_word(store):
    found = vs.name_passages("Giorgio Vanni", limit=3, max_documents=30)
    sources = [c["source"] for c in found]
    # the passage with the name twice first; the same text at two addresses only once
    assert sources[0] == "https://turismo.example.org/natale/"
    assert len(found) == 2
    assert "https://www.example.org/news/bilancio" not in sources   # «Giorgio» and «Vannini» are not the name


def test_a_common_name_or_an_unknown_one_gives_nothing(store):
    assert vs.name_passages("San Benedetto", limit=3, max_documents=30) == []
    assert vs.name_passages("Max Gazzè", limit=3, max_documents=30) == []
    assert vs.name_passages("Vanni", limit=3, max_documents=30) == []


def test_names_of_the_question():
    assert rag._names_in("Hai qualche informazione su Giorgio Vanni nella tua knowledge? Ho 80 anni") == ["Giorgio Vanni"]
    assert rag._names_in("Quando Giorgio Vanni suona?") == ["Quando Giorgio Vanni", "Giorgio Vanni"]
    assert rag._names_in("chi è Max Gazzè?") == ["Max Gazzè"]
    assert rag._names_in("quando c'è il prossimo consiglio comunale?") == []


def test_name_hits_skip_the_documents_already_chosen(store):
    hits = rag._name_hits("chi è Giorgio Vanni?", {"https://turismo.example.org/natale/"})
    assert [c["source"] for c in hits] in (["https://news.example.org/natale"], ["https://www.example.org/news/natale"])
