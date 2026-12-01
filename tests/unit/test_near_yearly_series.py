"""Yearly versions whose titles were reworded from one year to the next (vector_store._build_versions):
joined when both titles name the year as an edition and share most of their words; acts, titles with a
date or an act number, and documents of the same year never."""
from indexer import vector_store as vs

PORTAL = "https://example.org/?page_id=36046"


def _doc(voceamt, detail, title, text="Comune di Esempio, Amministrazione trasparente: testo."):
    return {"source": f"{PORTAL}&voceamt={voceamt}&dettaglio={detail}", "title": title, "doc_type": "pdf",
            "chunk_index": 0, "origin": "amt", "text": f"{title}\n\n{text}"}


NOTICE_2025 = _doc(544, 1, "AVVISO DI PROCEDURA SELETTIVA, PER L'ATTRIBUZIONE DI DIFFERENZIALI STIPENDIALI ALL'INTERNO "
                   "DELLE AREE DI CLASSIFICAZIONE DEL PERSONALE … DI RUOLO DEL COMUNE DI SAN BENEDETTO DEL TRONTO "
                   "ANNO 2025..")
NOTICE_2026 = _doc(544, 2, "AVVISO DI PROCEDURA SELETTIVA PER L'ATTRIBUZIONE DI DIFFERENZIALI STIPENDIALI ALL'INTERNO "
                   "DELLE AREE RISERVATA AI DIPENDENTI A TEMPO INDETERMINATO DEL COMUNE DI SAN BENEDETTO DEL "
                   "TRONTO - ANNO 2026")
OTHER_NOTICE = _doc(544, 3, "AVVISO PUBBLICO DI MOBILITÀ ESTERNA PER LA COPERTURA DI UN POSTO - ANNO 2026")


def test_a_reworded_notice_of_the_next_year_is_its_latest_version():
    versions = vs._build_versions([NOTICE_2025, NOTICE_2026, OTHER_NOTICE])
    assert versions[NOTICE_2025["source"]] == (2025, 2026, NOTICE_2026["source"])
    assert versions[NOTICE_2026["source"]] == (2026, 2026, NOTICE_2026["source"])
    assert OTHER_NOTICE["source"] not in versions


def test_acts_dates_numbers_and_the_same_year_are_never_joined():
    act = "Numero: 12; Data: 10/03/2025; Tipo: Delibera di Giunta"
    acts = [_doc(49, 10, "VARIAZIONE AL BILANCIO DI PREVISIONE 2025/2027 - APPLICAZIONE QUOTA DEL RISULTATO", act),
            _doc(49, 11, "VARIAZIONE AL BILANCIO DI PREVISIONE 2026/2028 - SECONDA APPLICAZIONE QUOTA DEL RISULTATO",
                 act.replace("2025", "2026"))]
    dated = [_doc(206, 20, "APERTURA STRAORDINARIA SALA ASTA DEL 24.12.2024 - ANNO 2024"),
             _doc(206, 21, "APERTURA STRAORDINARIA DELLA SALA ASTA - ANNO 2025")]
    numbered = [_doc(556, 30, "SERVIZIO DI PULIZIA N. 3 LOTTI ANNO 2024"),
                _doc(556, 31, "SERVIZIO DI PULIZIA DEI LOTTI ANNO 2025")]
    same_year = [_doc(33, 40, "PIANO DELLE AZIONI POSITIVE ANNO 2025"),
                 _doc(33, 41, "PIANO DELLE AZIONI POSITIVE E DEL BENESSERE ANNO 2025")]
    assert vs._build_versions(acts + dated + numbered + same_year) == {}


def test_near_titles_are_not_joined_in_a_chain():
    plans = [_doc(33, 50, "Piano esecutivo di gestione anni 2016/2018"),
             _doc(33, 51, "Piano esecutivo di gestione e piano degli obiettivi anni 2018/2020"),
             _doc(33, 52, "Piano esecutivo di gestione e piano degli obiettivi e della performance anni 2021/2023")]
    versions = vs._build_versions(plans)
    # 2018 is near 2020 only; 2020 is near both, and its latest version is the plan of 2023
    assert versions[plans[0]["source"]] == (2018, 2020, plans[1]["source"])
    assert versions[plans[1]["source"]] == (2020, 2023, plans[2]["source"])
    assert versions[plans[2]["source"]] == (2023, 2023, plans[2]["source"])


def test_exact_series_are_kept():
    old = _doc(18, 60, "Compensi degli amministratori anno 2022")
    new = _doc(18, 61, "Compensi degli amministratori anno 2025")
    versions = vs._build_versions([old, new])
    assert versions[old["source"]] == (2022, 2025, new["source"])
