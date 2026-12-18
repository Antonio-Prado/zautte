"""Misspelled words of a question that found nothing (api/typos.py, rag._retrieve_spelled)."""
from api import rag, typos

WORDS = frozenset({"segretario", "segretaria", "rifiuti", "rifugiati", "vigili", "tigli", "anagrafe",
                   "residenza", "residenze", "passaporto", "tributi"})


def unknown(word):
    return False


def test_distance_counts_swaps_as_one():
    assert typos.distance("rifuiti", "rifiuti", 2) == 1
    assert typos.distance("rifuiti", "rifugiati", 2) == 2
    assert typos.distance("sgreario", "segretario", 2) == 2
    assert typos.distance("anagarfe", "anagrafe", 1) == 1
    assert typos.distance("abcdefgh", "zzzzzzzz", 2) == 3


def test_closest_word():
    assert typos.closest("sgreario", WORDS) == "segretario"
    assert typos.closest("rifuiti", WORDS) == "rifiuti"
    assert typos.closest("residnza", WORDS) == "residenza"
    # two words at the same distance: no guess
    assert typos.closest("residenzi", WORDS) is None
    assert typos.closest("vigli", WORDS) == "vigili"
    # a short word may be one letter away, not two
    assert typos.closest("trbuto", WORDS) is None
    # the first letter stays: «descrivi» is a word, not «scrivi» misspelled
    assert typos.closest("descrivi", WORDS | {"scrivi"}) is None
    assert typos.closest("vigli", {"tigli"}) is None


def test_the_question_of_the_report_is_corrected():
    q = "come si chiama il sgreario generale"
    assert typos.corrected(q, WORDS, unknown) == "come si chiama il segretario generale"


def test_names_short_words_and_words_of_the_index_stay():
    assert typos.corrected("Chi è Franco Franchi?", WORDS, unknown) == "Chi è Franco Franchi?"
    assert typos.corrected("cambio di residenzi", WORDS, unknown) == "cambio di residenzi"
    assert typos.corrected("orari IMU", WORDS, unknown) == "orari IMU"
    # a word some page has is no misspelling
    assert typos.corrected("rifuiti", WORDS, lambda w: True) == "rifuiti"
    # no word index: nothing is corrected
    assert typos.corrected("rifuiti", WORDS, lambda w: None) == "rifuiti"


def test_the_first_word_keeps_its_capital():
    assert typos.corrected("Anagarfe, orari?", WORDS, unknown) == "Anagrafe, orari?"


def test_vocabulary_of_facts_and_synonyms():
    facts = [{"keywords": {"segretario", "dirigenti"}, "require_any": {"comandante"}}]
    synonyms = {"tassa rifiuti": ["tari", "spazzatura"], "aperto": {"add": ["orari", "apertura"],
                                                                      "unless": ["consiglio"]}}
    assert typos.vocabulary(facts, synonyms) == {"segretario", "dirigenti", "comandante", "tassa",
                                                 "rifiuti", "spazzatura", "aperto", "orari", "apertura"}


def test_search_again_only_when_nothing_was_found(monkeypatch):
    searched = []

    def fake_retrieve(query, top_k=rag.RETRIEVAL_TOP_K, cited=None):
        searched.append(query)
        return [{"source": "https://example.org/segretario", "score": 0.55}] if "segretario" in query else []

    monkeypatch.setattr(rag, "retrieve_context", fake_retrieve)
    monkeypatch.setattr(rag, "index_knows", unknown)
    monkeypatch.setattr(rag, "_KNOWN_FACTS", rag._parse_known_facts([
        {"keywords": ["segretario"], "title": "Segretario", "text": "...", "source": "https://example.org/s"}]))
    monkeypatch.setattr(rag, "_dynamic_known_facts", list)
    monkeypatch.setattr(rag, "_SYNONYMS", {})

    chunks, query = rag._retrieve_spelled("come si chiama il sgreario generale", [])
    assert query == "come si chiama il segretario generale"
    assert searched == ["come si chiama il sgreario generale", "come si chiama il segretario generale"]
    assert len(chunks) == 1

    searched.clear()
    chunks, query = rag._retrieve_spelled("chi è il segretario generale", [])
    assert query == "chi è il segretario generale" and searched == [query] and chunks

    # nothing to correct: one search only
    searched.clear()
    chunks, query = rag._retrieve_spelled("Chi è Franco Franchi?", [])
    assert chunks == [] and searched == ["Chi è Franco Franchi?"]


def test_index_knows_the_words_of_the_bm25_index(monkeypatch):
    from rank_bm25 import BM25Okapi

    from indexer import vector_store as vs
    monkeypatch.setattr(vs, "_bm25", None)
    assert vs.index_knows("segretario") is None
    monkeypatch.setattr(vs, "_bm25", BM25Okapi([vs._tokenize("Il segretario generale"), vs._tokenize("Rifiuti")]))
    assert vs.index_knows("segretario") is True
    assert vs.index_knows("Rifiuti") is True
    assert vs.index_knows("sgreario") is False
    assert vs.index_knows("123") is False
