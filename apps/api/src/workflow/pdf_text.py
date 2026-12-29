"""Plain text out of an uploaded PDF of example events.

The file is read in memory and thrown away: only text, and only after the caller scrubs
it, ever reaches a model. Limits keep a hostile or enormous file from costing anything:
size, page count and the amount of text kept are all capped.
"""

import io

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 30
MAX_CHARS = 12_000


class PdfError(Exception):
    """A reason the lead can act on, safe to show."""


def extract_text(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise PdfError("That PDF is over 5 MB. Upload a smaller one.")
    if not data.startswith(b"%PDF"):
        raise PdfError("That file is not a PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PdfError("That PDF is password protected.")
        pages = reader.pages[:MAX_PAGES]
        text = "\n".join((page.extract_text() or "") for page in pages)
    except PdfError:
        raise
    except (PyPdfError, ValueError, KeyError, OSError, RecursionError):
        raise PdfError("I could not read that PDF.") from None
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if not text:
        raise PdfError("That PDF has no readable text (a scan or images only).")
    return text[:MAX_CHARS]
