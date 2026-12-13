"""Turn an uploaded file into clean text chunks.

Supported: PDF, Word (.docx), Markdown, plain text, HTML, CSV.
Markdown is split on '## ' headings; everything else into ~900-character pieces on paragraph breaks.
"""

import io
import re
from dataclasses import dataclass
from html.parser import HTMLParser

SUPPORTED = (".pdf", ".docx", ".md", ".markdown", ".txt", ".html", ".htm", ".csv")
CHUNK_CHARS = 900


class UnsupportedFileError(ValueError):
    pass


@dataclass
class Piece:
    heading: str
    text: str


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag in ("p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        import pdfplumber

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n\n".join(page.extract_text() or "" for page in pdf.pages)
    if name.endswith(".docx"):
        import docx

        d = docx.Document(io.BytesIO(data))
        lines = []
        for p in d.paragraphs:
            if not p.text.strip():
                continue
            style = (p.style.name or "").lower() if p.style is not None else ""
            lines.append(f"## {p.text.strip()}" if style.startswith("heading") else p.text.strip())
        for table in d.tables:
            for row in table.rows:
                lines.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n\n".join(lines)
    if name.endswith((".html", ".htm")):
        parser = _HTMLText()
        parser.feed(data.decode("utf-8", "ignore"))
        return "".join(parser.parts)
    if name.endswith(SUPPORTED):
        return data.decode("utf-8", "ignore")
    raise UnsupportedFileError(f"Unsupported file type. Upload one of: {', '.join(SUPPORTED)}")


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _split_long(heading: str, body: str) -> list[Piece]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    pieces, current = [], ""
    for para in paragraphs:
        while len(para) > CHUNK_CHARS * 1.5:  # one giant paragraph: cut on sentence ends
            cut = para.rfind(". ", 0, CHUNK_CHARS) + 1 or CHUNK_CHARS
            if current:
                pieces.append(current)
                current = ""
            pieces.append(para[:cut].strip())
            para = para[cut:].strip()
        if current and len(current) + len(para) > CHUNK_CHARS:
            pieces.append(current)
            current = ""
        current = f"{current}\n\n{para}".strip()
    if current:
        pieces.append(current)
    if len(pieces) == 1:
        return [Piece(heading, pieces[0])]
    return [Piece(f"{heading} (part {i + 1})", p) for i, p in enumerate(pieces)]


def chunk(filename: str, text: str) -> list[Piece]:
    text = _clean(text)
    if not text:
        return []
    title_match = re.search(r"^# (.+)$", text, flags=re.M)
    title = title_match.group(1).strip() if title_match else re.sub(r"\.[^.]+$", "", filename)
    sections = re.split(r"^#{2,3} ", text, flags=re.M)
    pieces: list[Piece] = []
    intro = re.sub(r"^# .+$", "", sections[0], flags=re.M).strip()
    if intro:
        pieces += _split_long(title, intro)
    for sec in sections[1:]:
        heading, _, body = sec.partition("\n")
        if body.strip():
            pieces += _split_long(f"{title} > {heading.strip()}", body.strip())
    return pieces
