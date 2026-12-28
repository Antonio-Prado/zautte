"""
Text extraction from PDF documents using pypdf (pure Python, no compilation).
"""

import contextlib
import json
import logging
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from config.settings import (
    PDF_MAX_CHARS,
    PDF_MAX_PAGES,
    PDF_MAX_SECONDS,
    PDF_OCR,
    PDF_OCR_DPI,
    PDF_OCR_LANG,
    PDF_OCR_MAX_PAGES,
    PDF_OCR_MAX_SECONDS,
    PDF_QUALITY_FILE,
    now_local,
)

log = logging.getLogger(__name__)

# How the last PDF was read: "pypdf", "pdfminer", "ocr" or "none" (no legible text at all). The
# callers that know the document's address log the last two with record_pdf_quality(): those files
# are not what the law asks of a published document (PDF/A with searchable text).
last_method = ""


class _TimedOut(Exception):
    pass


@contextlib.contextmanager
def _time_limit(seconds: int):
    """Interrupts a single page that never finishes (a hostile file can make the parser loop for
    hours inside one call). Needs SIGALRM and the main thread; elsewhere the check between pages remains."""
    if seconds <= 0 or not hasattr(signal, "setitimer") or threading.current_thread() is not threading.main_thread():
        yield
        return

    def _raise(signum, frame):
        raise _TimedOut

    previous = signal.signal(signal.SIGALRM, _raise)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def extract_text_from_pdf(pdf_path: str | Path) -> str:
    """
    Extract text from a PDF page by page.
    Return the concatenated text, or an empty string on error.
    """
    global last_method
    from pypdf import PdfReader

    last_method = "pypdf"
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        log.warning(f"PDF not found: {pdf_path}")
        return ""

    try:
        started = time.monotonic()
        parts: list[str] = []
        chars = 0
        try:
            with _time_limit(PDF_MAX_SECONDS):
                reader = PdfReader(str(pdf_path))
                for page_num, page in enumerate(reader.pages, start=1):
                    if page_num > PDF_MAX_PAGES:
                        log.warning(f"PDF {pdf_path.name}: only the first {PDF_MAX_PAGES} pages are read")
                        break
                    if time.monotonic() - started > PDF_MAX_SECONDS:
                        raise _TimedOut
                    text = page.extract_text() or ""
                    if text.strip():
                        parts.append(f"[Pagina {page_num}]\n{text.strip()}")
                        chars += len(parts[-1])
                    if chars > PDF_MAX_CHARS:
                        log.warning(f"PDF {pdf_path.name}: text cut at {PDF_MAX_CHARS} characters")
                        break
        except _TimedOut:
            log.warning(f"PDF {pdf_path.name}: reading stopped after {PDF_MAX_SECONDS} s, "
                        f"{len(parts)} pages kept")

        full_text = "\n\n".join(parts)[:PDF_MAX_CHARS]
        if not full_text.strip():
            full_text = _fallback_text(pdf_path, "no text")
        else:
            full_text = _with_spaces(pdf_path, full_text)
        return _with_ocr(pdf_path, full_text)

    except Exception as e:  # noqa: BLE001 - pypdf raises heterogeneous exception types on corrupt PDFs
        text = _with_ocr(pdf_path, _fallback_text(pdf_path, str(e)))
        if not text:
            log.error(f"PDF extraction error {pdf_path.name}: {e}")
        return text


# «successivaalleore01:00delgiornoseguente», «OriginalediDeliberazionedelConsiglioComunale»: in the
# justified lines of some PDFs (the acts made with OnlyOffice and iText) the gap between two words is
# a movement of the pen, not a space character, and pypdf joins the words. A word of that length is
# found neither by its letters nor by its meaning. pdfminer reads the gaps.
_RUN_TOGETHER = re.compile(r"[^\W\d_]{22,}", re.UNICODE)
_RUN_TOGETHER_MIN = 3     # words of 22 letters or more before the other reader is tried


def run_together(text: str) -> int:
    """How many words of 22 letters or more a text has: in Italian almost none exists, so three in
    one document are words that lost the spaces between them."""
    return len(_RUN_TOGETHER.findall(text))


def _with_spaces(pdf_path: Path, text: str) -> str:
    """The text of pypdf, or the one of pdfminer when pypdf joined the words and pdfminer did not.
    pdfminer's text is taken only if it is text, about as long, and has at most half of those words:
    a file with long strings of letters of its own (a digest, a key) gives them with both readers."""
    global last_method
    joined = run_together(text)
    if joined < _RUN_TOGETHER_MIN:
        return text
    other = _fallback_text(pdf_path, f"{joined} words run together")
    if other and legible(other) and len(other) >= 0.7 * len(text) and run_together(other) * 2 <= joined:
        return other
    last_method = "pypdf"
    return text


def _fallback_text(pdf_path: Path, reason: str) -> str:
    """The text through pdfminer, when pypdf gave up or found nothing: pypdf stops on a content
    stream with too many tokens («Reached maximum number of tokens per stream», a large drawing), on
    a stream above its decompression limit or on a malformed object, and pdfminer, slower, reads
    them. "" when pdfminer is not installed or fails too."""
    try:
        from pdfminer.high_level import extract_text
    except ImportError:
        return ""
    try:
        with _time_limit(PDF_MAX_SECONDS):
            raw = extract_text(str(pdf_path), maxpages=PDF_MAX_PAGES) or ""
    except _TimedOut:
        log.warning(f"PDF {pdf_path.name}: pdfminer stopped after {PDF_MAX_SECONDS} s")
        return ""
    except Exception as e:  # noqa: BLE001 - pdfminer raises its own heterogeneous exceptions
        log.warning(f"PDF {pdf_path.name}: pdfminer failed too ({e})")
        return ""
    parts = []
    for n, page in enumerate(raw.split("\f"), start=1):
        if page.strip():
            parts.append(f"[Pagina {n}]\n{page.strip()}")
    text = "\n\n".join(parts)[:PDF_MAX_CHARS]
    if text.strip():
        global last_method
        last_method = "pdfminer"
        log.info(f"PDF {pdf_path.name}: read with pdfminer ({reason[:60]})")
    return text


# --------------------------------------------------------------------------- OCR

_GOOD_CHARS = re.compile(r"[\w\s.,;:'’\"«»()\-–/%€&+*=§°º]", re.UNICODE)
_LETTERS = re.compile(r"[^\W\d_]", re.UNICODE)


# What is left out before a text is judged a second time: the marks of the pages, written by this
# module, and the dots, lines and dashes a form leaves to write on.
_PAGE_MARK = re.compile(r"\[Pagina \d+\]")
_FILL_IN = re.compile(r"…+|[._\-–—=*·]{3,}")
_WORD = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
_VOWEL = re.compile(r"[aeiouyàèéìíòóùú]", re.IGNORECASE)
# A word («dell'art.») or a number («1.250,00», «31/12/2026», «7%») as people
# write them, with the punctuation around it: not «!!4!», «8,-1» or «/0/1/2».
_WELL_FORMED = re.compile(r"[(\"'«“‘]*(?:[^\W\d_]+(?:['’./\-–][^\W\d_]*)*|[+\-–€]?\d+(?:[.,:/\-–]\d+)*)"
                          r"[)\"'»”’.,;:!?%€°ªº]*", re.UNICODE)
_WELL_FORMED_MAX = 40     # longer strings are not words: a digest, a key


def _mostly_letters(text: str) -> bool:
    """At least twenty letters, letters at least a third of the characters, and no more than a fifth
    of odd characters."""
    letters = len(_LETTERS.findall(text))
    if letters < 20:
        return False
    chars = [c for c in text if not c.isspace()]
    bad = sum(1 for c in chars if not _GOOD_CHARS.match(c))
    return letters >= 0.35 * len(chars) and bad <= 0.2 * len(chars)


def _table_of_figures(text: str) -> bool:
    """A table: few letters, because it is made of numbers, but real words among them (at least ten,
    five of them different), half of what stands between two spaces a word or a number as people
    write them, and no more than a fifth of odd characters."""
    words = [w.lower() for w in _WORD.findall(text) if _VOWEL.search(w)]
    if len(words) < 10 or len(set(words)) < 5:
        return False
    chars = [c for c in text if not c.isspace()]
    if sum(1 for c in chars if not _GOOD_CHARS.match(c)) > 0.2 * len(chars):
        return False
    tokens = text.split()
    good = sum(1 for t in tokens if len(t) <= _WELL_FORMED_MAX and _WELL_FORMED.fullmatch(t))
    return good >= 0.5 * len(tokens)


def legible(text: str) -> bool:
    """Whether the text a reader gave is text at all. A scan gives nothing; a PDF whose fonts have no
    Unicode map (PDF24 with an old Ghostscript) gives control codes, digits and punctuation in place
    of the letters. A page of prose is mostly letters; a form is, once the dots to write on are left
    out; a table of figures is not, and is told from that garbage by its words and numbers, written
    as people write them. Judged on the raw text, before the control codes are removed."""
    stripped = text.strip()
    if _mostly_letters(stripped):
        return True
    bare = _FILL_IN.sub(" ", _PAGE_MARK.sub(" ", stripped))
    return _mostly_letters(bare) or _table_of_figures(bare)


def ocr_available() -> bool:
    """pdftoppm (poppler-utils) and tesseract are installed, and the setting allows them."""
    if PDF_OCR == "off":
        return False
    found = bool(shutil.which("pdftoppm") and shutil.which("tesseract"))
    if PDF_OCR == "on" and not found:
        log.warning("PDF_OCR=on but pdftoppm or tesseract is missing: no OCR")
    return found


def _with_ocr(pdf_path: Path, text: str) -> str:
    """The text as read (raw, cleaned here), or the OCR of the pages when that text is not legible
    and OCR is available."""
    global last_method
    if legible(text):
        return _clean_pdf_text(text)
    last_method = "none"
    if not ocr_available():
        return _clean_pdf_text(text)
    recognised = _clean_pdf_text(ocr_text(pdf_path))
    if legible(recognised):
        last_method = "ocr"
        log.info(f"PDF {pdf_path.name}: read with OCR ({len(recognised)} characters)")
        return recognised
    return _clean_pdf_text(text)


def record_pdf_quality(url: str, chars: int, document: str = "", attachment: str = "") -> None:
    """Logs the PDF just read when it had no legible text of its own (`last_method` "ocr" or "none"):
    one JSON line in PDF_QUALITY_FILE, for the weekly report to the offices that publish them."""
    if last_method not in ("ocr", "none"):
        return
    entry = {"ts": now_local().isoformat(timespec="seconds"), "url": url, "document": document,
             "attachment": attachment, "method": last_method, "chars": chars}
    try:
        PDF_QUALITY_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(PDF_QUALITY_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        log.warning(f"PDF quality log not written: {e}")


def ocr_text(pdf_path: Path, max_pages: int = PDF_OCR_MAX_PAGES, dpi: int = PDF_OCR_DPI,
             lang: str = PDF_OCR_LANG, max_seconds: int = PDF_OCR_MAX_SECONDS) -> str:
    """The pages rendered with pdftoppm and read with tesseract, «[Pagina n]» before each; what was
    read within `max_seconds` is kept."""
    started = time.monotonic()
    parts: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="ocr-") as tmp:
            prefix = str(Path(tmp) / "pg")
            subprocess.run(["pdftoppm", "-r", str(dpi), "-gray", "-png", "-f", "1", "-l", str(max_pages),
                            str(pdf_path), prefix], check=True, capture_output=True, timeout=max_seconds)
            pages = sorted(Path(tmp).glob("pg-*.png"))
            for n, page in enumerate(pages, start=1):
                left = max_seconds - (time.monotonic() - started)
                if left <= 1:
                    log.warning(f"PDF {pdf_path.name}: OCR stopped after {max_seconds} s, {n - 1} pages kept")
                    break
                out = subprocess.run(["tesseract", str(page), "stdout", "-l", lang], check=True,
                                     capture_output=True, timeout=left)
                page_text = out.stdout.decode("utf-8", errors="replace").strip()
                if page_text:
                    parts.append(f"[Pagina {n}]\n{page_text}")
            if len(pages) >= max_pages:
                log.info(f"PDF {pdf_path.name}: OCR of the first {max_pages} pages only")
    except subprocess.TimeoutExpired:
        log.warning(f"PDF {pdf_path.name}: OCR stopped after {max_seconds} s, {len(parts)} pages kept")
    except (subprocess.CalledProcessError, OSError) as e:
        log.warning(f"PDF {pdf_path.name}: OCR failed ({str(e)[:120]})")
    return "\n\n".join(parts)[:PDF_MAX_CHARS]


def ocr_image(image_path: Path, lang: str = PDF_OCR_LANG, max_seconds: int = PDF_OCR_MAX_SECONDS) -> str:
    """The text tesseract reads in an image file (a scanned attachment published as .jpg or .png);
    "" when OCR is not available, finds nothing legible or fails."""
    if not ocr_available():
        return ""
    try:
        out = subprocess.run(["tesseract", str(image_path), "stdout", "-l", lang], check=True,
                             capture_output=True, timeout=max_seconds)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError) as e:
        log.warning(f"image {image_path.name}: OCR failed ({str(e)[:120]})")
        return ""
    text = _clean_pdf_text(out.stdout.decode("utf-8", errors="replace").strip())
    if not legible(text):
        return ""
    log.info(f"image {image_path.name}: read with OCR ({len(text)} characters)")
    return text[:PDF_MAX_CHARS]


def _clean_pdf_text(text: str) -> str:
    # Remove null bytes and control characters (except \t \n \r)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    # Remove the Unicode replacement character and surrogates
    text = re.sub(r"[\ufffd\ufffe\uffff]", "", text)
    text = re.sub(r"[\ud800-\udfff]", "", text)
    # Remove very long "words" without spaces (base64, hashes, binary)
    text = re.sub(r"\S{200,}", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines = [line for line in text.splitlines() if re.search(r"[a-zA-ZÀ-ÿ0-9]", line)]
    return "\n".join(lines).strip()


def _meta_str(val) -> str:
    """Convert a PDF metadata value to a string (pypdf may return bytes)."""
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="replace").strip()
    if val is None:
        return ""
    return str(val).strip()


def get_pdf_metadata(pdf_path: str | Path) -> dict:
    from pypdf import PdfReader

    pdf_path = Path(pdf_path)
    try:
        reader = PdfReader(str(pdf_path))
        meta = reader.metadata or {}
        return {
            "title": _meta_str(meta.get("/Title")) or pdf_path.stem,
            "author": _meta_str(meta.get("/Author")),
            "pages": len(reader.pages),
        }
    except Exception:  # noqa: BLE001 - pypdf raises heterogeneous exception types on corrupt PDFs
        return {"title": pdf_path.stem, "author": "", "pages": 0}
