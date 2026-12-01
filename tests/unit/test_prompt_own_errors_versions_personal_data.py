"""Rules of 1/12/2026: an error of a previous answer that the context contradicts is said openly (the answer
had denied a real mistake and called the user's premise, which repeated its own words, unconfirmed); with
two yearly versions of a document the latest is used and each detail is given to its year (the signatory
of 2025 was given to the notice of 2026); people's personal data are not given (the birth date of an
officer came from his CV)."""
from config import settings


def _flat(text):
    return " ".join(text.split())


def test_an_error_of_a_previous_answer_is_said_openly():
    it, en = _flat(settings.SYSTEM_PROMPT_IT), _flat(settings.SYSTEM_PROMPT_EN)
    assert "Quando il CONTESTO smentisce una cosa che hai scritto tu in una risposta precedente" in it
    assert "Non negare e non sminuire un tuo errore" in it
    assert "l'errore era nella tua risposta" in it
    assert "When the CONTEXT contradicts something you wrote in a previous answer" in en
    assert "Do not deny or play down a mistake of yours" in en
    # an older answer too, not only the last one («perché non hai dato priorità ai documenti più recenti?»)
    assert "Vale per ogni tua risposta precedente, non solo per l'ultima" in it
    assert "This holds for any previous answer of yours, not only the last one" in en
    # a question asking for confirmation still does not say there is a mistake
    assert "Una domanda di conferma non dice che c'è un errore" in it
    assert "do not change your answer just because the user insists or doubts" in en
    # the old wording that forbade saying a correction is gone
    assert "che devi correggerti" not in it and "that you must correct yourself" not in en


def test_the_latest_yearly_version_and_each_detail_to_its_year():
    it, en = _flat(settings.SYSTEM_PROMPT_IT), _flat(settings.SYSTEM_PROMPT_EN)
    assert "rispondi con la più recente, salvo che l'utente chieda un anno preciso" in it
    assert "non attribuire a un anno ciò che è scritto nel documento dell'altro" in it
    assert "answer with the latest, unless the user asks for a given year" in en
    assert "do not ascribe to one year what is written in the document of the other" in en


def test_no_personal_data_of_people():
    it, en = _flat(settings.SYSTEM_PROMPT_IT), _flat(settings.SYSTEM_PROMPT_EN)
    assert "Non riportare mai i loro dati personali, anche se compaiono in un documento pubblicato" in it
    assert "data e luogo di nascita" in it and "i recapiti di un ufficio, anche un cellulare, si possono dare" in it
    assert "Never give their personal data, even when it appears in a published document" in en
    assert "date and place of birth" in en and "the contacts of an office, even a mobile, may be given" in en
