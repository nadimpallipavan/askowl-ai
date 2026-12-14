"""Research assistant: answer a business question from web pages, with sources.

Modes
- links:   the user gives up to 5 links; we fetch them (safely) and either
           * offline: pick the sentences that best answer the question, grouped by source, or
           * with an LLM key: write a short report from those pages.
- web:     with an Anthropic key, Claude searches the web itself (web search tool) and writes a
           cited report. Search fees: $10 per 1,000 searches, capped by RESEARCH_MAX_SEARCHES.

Security: user-supplied links are fetched server-side, so we only allow http(s) to public
internet addresses (no localhost / private network / cloud metadata), follow at most 3
redirects (each re-checked), stop after RESEARCH_MAX_BYTES, and time out quickly.
"""

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx

from app.core import config
from app.services import ingest, llm, own_site
from app.services.rag import _analyze


class FetchError(ValueError):
    pass


@dataclass
class Source:
    url: str
    title: str = ""
    text: str = ""
    error: str = ""


@dataclass
class Report:
    question: str
    mode: str  # links-offline | links-ai | web-ai
    markdown: str
    sources: list = field(default_factory=list)  # [{"n": 1, "url", "title", "error"?}]


# ---------------- Safe fetching ----------------
def _check_public(url: str) -> None:
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("Only http:// and https:// links are allowed.")
    if config.RESEARCH_ALLOW_PRIVATE:
        return
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror as e:
        raise FetchError("This website address could not be found.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise FetchError("Links to private or internal network addresses are not allowed.")


def _title(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if not m:
        return ""
    title = re.sub(r"<[^>]*>", " ", m.group(1))  # no markup in titles
    return re.sub(r"\s+", " ", title).strip()[:200]


def fetch(url: str) -> Source:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    try:
        current = url
        with httpx.Client(timeout=10, follow_redirects=False, headers={"User-Agent": "AskOwlResearch/1.0"}) as client:
            for _ in range(4):
                if own_site.is_own(current):
                    if not own_site.is_public_page(current):
                        raise FetchError("Only public pages of this site can be read.")
                    target, extra = own_site.internal(current)
                else:
                    _check_public(current)
                    target, extra = current, {}
                with client.stream("GET", target, headers=extra) as r:
                    if r.is_redirect and r.headers.get("location"):
                        current = urljoin(current, r.headers["location"])
                        continue
                    if r.status_code >= 400:
                        raise FetchError(f"The website answered with error {r.status_code}.")
                    data = b""
                    for chunk in r.iter_bytes():
                        data += chunk
                        if len(data) > config.RESEARCH_MAX_BYTES:
                            break
                    ctype = r.headers.get("content-type", "").lower()
                    break
            else:
                raise FetchError("Too many redirects.")
        if "pdf" in ctype or current.lower().endswith(".pdf"):
            text, title = ingest.extract_text("page.pdf", data), ""
        else:
            html = data.decode("utf-8", "ignore")
            text, title = ingest.extract_text("page.html", data), _title(html)
        text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
        if len(text) < 40:
            raise FetchError("No readable text on this page (it may need JavaScript).")
        return Source(url=current, title=title or urlparse(current).hostname or current, text=text)
    except FetchError as e:
        return Source(url=url, error=str(e))
    except httpx.HTTPError:
        return Source(url=url, error="Could not load this page (timeout or connection error).")


# ---------------- Offline report ----------------
def _sentences(text: str) -> list[str]:
    """Sentences inside each paragraph/line, so headings and menus never glue onto real sentences."""
    out = []
    for block in re.split(r"\n+", text):
        block = re.sub(r"\s+", " ", block).strip()
        out += [s.strip() for s in re.split(r"(?<=[.!?])\s+", block) if 40 <= len(s.strip()) <= 400]
    return out


def _offline(question: str, sources: list[Source]) -> str:
    q = {t for t in _analyze(question) if " " not in t}
    out = [
        f"# {question}",
        "",
        "_Key sentences from your links that match the question (no AI model used)._",
        "",
    ]
    found = False
    for n, s in enumerate(sources, 1):
        if s.error:
            continue
        scored = []
        for i, sent in enumerate(_sentences(s.text)):
            words = {t for t in _analyze(sent) if " " not in t}
            score = len(q & words)
            if score:
                scored.append((score, i, sent))
        best = sorted(sorted(scored, reverse=True)[:4], key=lambda x: x[1])
        if best:
            found = True
            out += [f"## {s.title} [{n}]", ""] + [f"- {sent} [{n}]" for _, _, sent in best] + [""]
    if not found:
        out += [
            "None of the pages mention the words in your question. Try other links or different wording.",
            "",
        ]
    return "\n".join(out).strip()


# ---------------- AI reports ----------------
REPORT_PROMPT = """You are a business research analyst writing for the owner of {org}.
Write a short, practical report in Markdown that answers the question.
Structure: '# <title>', a 2-3 sentence summary, '## Key findings' as bullet points,
'## What this means for {org}' with 2-4 concrete suggestions.
Cite sources with [n] after each fact. Use ONLY the provided sources; if they don't answer
something, say so. No information about private individuals."""


def _links_ai(question: str, org_name: str, sources: list[Source]) -> str | None:
    usable = [(n, s) for n, s in enumerate(sources, 1) if not s.error]
    if not usable:
        return None
    material = "\n\n".join(f"SOURCE [{n}] {s.title} ({s.url})\n{s.text[:12000]}" for n, s in usable)
    return llm.generate(REPORT_PROMPT.format(org=org_name), f"QUESTION: {question}\n\n{material}", max_tokens=1500)


def _web_ai(question: str, org_name: str) -> tuple[str, list[dict]] | None:
    """Claude searches the web itself (Anthropic web search tool) and writes a cited report."""
    if config.LLM_PROVIDER != "anthropic" or not config.ANTHROPIC_API_KEY:
        return None
    messages = [
        {
            "role": "user",
            "content": f"QUESTION: {question}\n\nResearch this on the web, then write the report.",
        }
    ]
    body = {
        "model": config.ANTHROPIC_MODEL,
        "max_tokens": 2500,
        "system": REPORT_PROMPT.format(org=org_name).replace(
            "Use ONLY the provided sources", "Use the web search results as sources"
        ),
        "messages": messages,
        "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": config.RESEARCH_MAX_SEARCHES}],
    }
    headers = {
        "x-api-key": config.ANTHROPIC_API_KEY,
        "anthropic-version": config.ANTHROPIC_VERSION,
        "content-type": "application/json",
    }
    try:
        content: list = []
        for _ in range(3):  # long searches can pause; send the paused turn back to continue
            r = httpx.post("https://api.anthropic.com/v1/messages", headers=headers, json=body, timeout=120)
            r.raise_for_status()
            data = r.json()
            content = data["content"]
            if data.get("stop_reason") != "pause_turn":
                break
            body["messages"] = messages + [{"role": "assistant", "content": content}]
        return parse_web_response(content)
    except Exception as exc:
        print(f"[research] web search failed: {exc}")
        return None


def parse_web_response(content: list) -> tuple[str, list[dict]]:
    """Turn Claude's text blocks + citations into Markdown with [n] markers and a source list."""
    sources: dict[str, dict] = {}
    parts = []
    for block in content:
        if block.get("type") != "text":
            continue
        text = block.get("text", "")
        marks = []
        for c in block.get("citations") or []:
            url = c.get("url")
            if not url:
                continue
            if url not in sources:
                sources[url] = {"n": len(sources) + 1, "url": url, "title": c.get("title") or url}
            marks.append(f"[{sources[url]['n']}]")
        parts.append(text + (" " + "".join(dict.fromkeys(marks)) if marks else ""))
    markdown = "".join(parts).strip()
    # Claude sometimes says "I'll search..." before the report; keep from the first heading on.
    if "\n# " in markdown:
        markdown = markdown[markdown.index("\n# ") + 1 :]
    return markdown, list(sources.values())


# ---------------- Entry point ----------------
def run(question: str, org_name: str, urls: list[str]) -> Report:
    question = question.strip()
    urls = [u.strip() for u in urls if u.strip()][: config.RESEARCH_MAX_LINKS]
    if not urls:
        web = _web_ai(question, org_name)
        if web is None:
            raise FetchError(
                "Add 1-5 links to research, or add an Anthropic API key so AskOwl can search the web itself."
            )
        markdown, sources = web
        return Report(question, "web-ai", markdown, sources)

    fetched = [fetch(u) for u in urls]
    if all(s.error for s in fetched):
        raise FetchError("None of the links could be read: " + "; ".join(f"{s.url}: {s.error}" for s in fetched))
    sources = [
        {"n": n, "url": s.url, "title": s.title or s.url, **({"error": s.error} if s.error else {})}
        for n, s in enumerate(fetched, 1)
    ]
    ai = _links_ai(question, org_name, fetched)
    if ai and not ai.strip().upper().startswith("UNKNOWN"):
        return Report(question, "links-ai", ai.strip(), sources)
    return Report(question, "links-offline", _offline(question, fetched), sources)
