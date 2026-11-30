from api import rag

SYNONYMS = {
    "CI": ["carta d'identità", "carta identità", "CIE"],
    "C.I.": ["carta d'identità", "carta identità", "CIE"],
    "cie": ["carta identità", "documento identità"],
}
IDENTITY_CARD = {
    "keywords": ["carta", "cie", "identità"],
    "require_any": ["identità", "cie", "rinnovo", "scadenza", "serve", "foto"],
    "title": "Identity card", "source": "https://example.org/it/services/identity-card", "text": "...",
}


def _with(func, query):
    old_synonyms, old_facts = rag._SYNONYMS, rag._KNOWN_FACTS
    rag._SYNONYMS = SYNONYMS
    rag._KNOWN_FACTS = rag._parse_known_facts([IDENTITY_CARD])
    try:
        return func(query)
    finally:
        rag._SYNONYMS, rag._KNOWN_FACTS = old_synonyms, old_facts


def _facts(query):
    return [c["title"] for c in _with(rag._inject_known_facts, query)]


def test_the_acronym_brings_the_fact_and_the_words():
    q = "Quanto tempo prima della scadenza posso procedere al rinnovo della CI"
    assert _facts(q) == ["Identity card"]
    assert "carta d'identità" in _with(rag.expand_query, q)
    assert _facts("Rinnovo della C.I. scaduta") == ["Identity card"]


def test_the_pronoun_is_not_the_acronym():
    for q in ["Quali scadenze ci sono questo mese?", "Ci vuole la foto?", "cosa ci serve per il passaporto",
              "rinnovo della ci"]:
        assert _facts(q) == [], q
        assert _with(rag.expand_query, q) == q, q


def test_the_acronym_is_a_whole_word():
    q = "Bilancio della CIIP e scadenza del rinnovo"
    assert _facts(q) == []
    assert _with(rag.expand_query, q) == q


def test_the_other_keys_match_as_before():
    assert _with(rag.expand_query, "rinnovo della cie") == "rinnovo della cie carta identità documento identità"
    assert _facts("rinnovo della CIE") == ["Identity card"]
