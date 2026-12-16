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
        if tag in ("script", "style", "noscript", "title", "head"):
            self._skip += 1
        elif tag in ("p", "br", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"):
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "title", "head") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _pdf_text(data: bytes) -> str:
    """PDF text with headings recovered from font size / bold, written as Markdown headings,
    so each section becomes its own searchable chunk."""
    from collections import Counter

    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        lines = []
        for page in pdf.pages:
            for ln in page.extract_text_lines() or []:
                chars = [c for c in ln.get("chars", []) if c.get("text", "").strip()]
                if not chars:
                    continue
                size = sum(c["size"] for c in chars) / len(chars)
                bold = sum("bold" in (c.get("fontname") or "").lower() for c in chars) > len(chars) / 2
                lines.append((ln["text"].strip(), round(size, 1), bold))
    if not lines:
        return ""
    weights = Counter()
    for text, size, _ in lines:
        weights[size] += len(text)
    body = weights.most_common(1)[0][0]
    biggest = max(size for _, size, _ in lines)

    out, para, title_done = [], [], False

    def flush():
        if para:
            out.append(" ".join(para))  # re-join lines that wrapped mid-sentence
            para.clear()

    for text, size, bold in lines:
        short = len(text) <= 80 and not text.endswith((".", ",", ";", ":"))
        is_heading = short and (size >= body * 1.12 or (bold and size >= body))
        if is_heading:
            flush()
            if not title_done and size == biggest and biggest > body * 1.3:
                out.append(f"# {text}")
                title_done = True
            else:
                out.append(f"## {text}")
        else:
            para.append(text)
            if text.endswith((".", "!", "?", ":")) and len(text) < 60:  # short last line ends a paragraph
                flush()
    flush()
    return "\n\n".join(out)


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        return _pdf_text(data)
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
    tops = re.findall(r"^# (.+)$", text, flags=re.M)
    if len(tops) > 1:  # "# HBO", "# Cloud DVR", ...: each top heading is a topic of its own, not the title
        title = re.sub(r"\.[^.]+$", "", filename)
        sections = re.split(r"^#{1,3} ", text, flags=re.M)
    else:
        title = tops[0].strip() if tops else re.sub(r"\.[^.]+$", "", filename)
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
