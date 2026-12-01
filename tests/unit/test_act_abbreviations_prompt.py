"""The abbreviations of the bodies that approved an act («delibera C.S. 157») are given as written: the
model wrote «delibera del Consiglio Comunale n. 157» for a passage that says «delibera C.S. 157»."""
from config import settings


def test_both_prompts_keep_the_abbreviations_as_written():
    it = " ".join(settings.SYSTEM_PROMPT_IT.split())
    en = " ".join(settings.SYSTEM_PROMPT_EN.split())
    assert "vanno riportate come sono scritte: non scioglierle a memoria" in it
    assert "se il CONTESTO non lo dà, lascia la sigla com'è" in it
    assert "are given as written: do not expand them from memory" in en
    assert "if the CONTEXT gives none, leave the abbreviation as it is" in en
