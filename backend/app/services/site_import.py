"""Import from your website: read a business's own pages into its knowledge base.

The admin gives the site's address and a page limit. In the background AskOwl:
1. loads the start page (following redirects, e.g. example.com → www.example.com);
2. reads robots.txt and skips anything it disallows, and uses the sitemap if there is one;
3. follows links on the same site only (www. and the bare domain count as the same site), skipping
   images, downloads other than PDFs, addresses with ?query parts, and pages marked noindex;
4. turns each page into text with its headings (menus, headers, footers and scripts are dropped;
   the <main>/<article> part is used when the page has one) and stores it as a document.

Running the import again updates pages already imported (matched by address) instead of adding copies.
This server's own homepage can be imported too: it's read straight from the app (see own_site.py).
Safety: http(s) only, every other address (and every redirect) must be on the public internet, 2 MB per
page (10 MB for PDFs), a pause between requests, a time limit, one import at a time per business.
"""

import hashlib
import ipaddress
import json
import logging
import re
import socket
import time
import urllib.robotparser
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.core.ratelimit import Limiter
from app.db import session
from app.db.models import Document, Organization, SiteImport
from app.services import documents, ingest, own_site

log = logging.getLogger(__name__)

USER_AGENT = "AskOwlBot/1.0 (imports pages for the site's owner)"
ROBOTS_AGENT = "AskOwlBot"
PAGE_BYTES = 2 * 1024 * 1024
PDF_BYTES = 10 * 1024 * 1024
MIN_TEXT = 80  # characters; less than this is usually a page that needs JavaScript
SKIP_EXT = re.compile(
    r"\.(jpe?g|png|gif|webp|svg|ico|bmp|tiff?|mp[34]|m4a|wav|ogg|webm|mov|avi|zip|gz|rar|7z|tar|exe|dmg|apk|"
    r"css|js|json|xml|rss|atom|woff2?|ttf|eot|docx?|xlsx?|pptx?|csv|ics)$",
    re.I,
)
INLINE = False  # tests: run in the calling thread

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="askowl-import")
imports_per_org = Limiter(config.SITE_IMPORTS_PER_HOUR, 60 * 60)


class SiteImportError(Exception):
    """A problem the admin can act on; the message is safe to show."""


# ---------------- Addresses ----------------
def normalize(url: str) -> str:
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    url, _ = urldefrag(url)
    p = urlparse(url)
    path = re.sub(r"/{2,}", "/", p.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    host = (p.hostname or "").lower()
    port = f":{p.port}" if p.port and p.port not in (80, 443) else ""
    query = f"?{p.query}" if p.query else ""
    return f"{p.scheme.lower()}://{host}{port}{path}{query}"


def site_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def check_public(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise SiteImportError("Enter your website address, like https://www.example.com")
    if config.SITE_IMPORT_ALLOW_PRIVATE:
        return
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except (socket.gaierror, UnicodeError) as e:
        raise SiteImportError("That website could not be found. Check the address for typos.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise SiteImportError("Addresses on private or internal networks are not allowed.")


# ---------------- Fetching ----------------
class Page:
    def __init__(self, url: str, status: int, ctype: str, data: bytes):
        self.url, self.status, self.ctype, self.data = url, status, ctype, data

    @property
    def is_pdf(self) -> bool:
        return "pdf" in self.ctype or urlparse(self.url).path.lower().endswith(".pdf")

    @property
    def is_html(self) -> bool:
        return "html" in self.ctype or (not self.ctype and not self.is_pdf)


def fetch(client: httpx.Client, url: str, same_site: str | None = None) -> Page:
    """GET with each redirect checked (public address; same site when same_site is given)."""
    current = url
    for _ in range(5):
        if same_site and site_of(current) != same_site:
            raise SiteImportError("Redirects to another website.")
        if own_site.is_own(current):
            if not own_site.is_public_page(current):
                raise SiteImportError("Not a public page.")
            target, extra = own_site.internal(current)
        else:
            check_public(current)
            target, extra = current, {}
        with client.stream("GET", target, headers=extra) as r:
            if r.is_redirect and r.headers.get("location"):
                nxt = urljoin(current, r.headers["location"])
                # "/pricing" → "/pricing/" only adds a slash: follow it as given, or it would loop
                current = nxt if normalize(nxt) == normalize(current) else normalize(nxt)
                continue
            ctype = r.headers.get("content-type", "").lower()
            limit = PDF_BYTES if "pdf" in ctype else PAGE_BYTES
            data = b""
            if r.status_code < 400:
                for part in r.iter_bytes():
                    data += part
                    if len(data) > limit:
                        raise SiteImportError("Too large.")
            return Page(current, r.status_code, ctype, data)
    raise SiteImportError("Too many redirects.")


# ---------------- Reading pages ----------------
class _PageParser(HTMLParser):
    SKIP = {
        "script",
        "style",
        "noscript",
        "svg",
        "iframe",
        "template",
        "nav",
        "footer",
        "aside",
        "form",
        "select",
        "button",
        "canvas",
        "dialog",
    }
    BLOCK = {
        "p",
        "div",
        "section",
        "tr",
        "table",
        "ul",
        "ol",
        "dl",
        "dt",
        "dd",
        "blockquote",
        "address",
        "header",
        "figure",
        "figcaption",
        "pre",
    }
    VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "area", "base", "col", "embed", "track"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.all: list[str] = []
        self.main: list[str] = []
        self.links: list[str] = []
        self.title = ""
        self.h1 = ""
        self.description = ""
        self.noindex = False
        self.nofollow = False
        self.canonical = ""
        self._skip_tag = ""  # the element being skipped (menu, footer, script...); only its own tags are counted
        self._skip_n = 0
        self._main = 0
        self._in_title = False
        self._in_h1 = False

    def _out(self, text: str) -> None:
        self.all.append(text)
        if self._main:
            self.main.append(text)

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag == "meta":
            name = a.get("name", "").lower()
            if name == "robots" or name == ROBOTS_AGENT.lower():
                content = a.get("content", "").lower()
                self.noindex |= "noindex" in content or "none" in content
                self.nofollow |= "nofollow" in content or "none" in content
            elif name == "description":
                self.description = a.get("content", "").strip()[:300]
        if tag == "link" and "canonical" in a.get("rel", "").lower():
            self.canonical = a.get("href", "")
        if tag == "title":
            self._in_title = True
            return
        if tag in self.VOID:
            if tag == "br":
                self._out("\n")
            return
        if self._skip_n:
            self._skip_n += tag == self._skip_tag
            return
        hidden = a.get("aria-hidden") == "true" or "hidden" in a
        if tag in self.SKIP or hidden or a.get("role") in ("navigation", "banner", "contentinfo"):
            self._skip_tag, self._skip_n = tag, 1
            return
        if tag in ("main", "article") or a.get("role") == "main":
            self._main += 1
        if tag == "h1":
            self._in_h1 = True
            self._out("\n\n# ")
        elif tag in ("h2", "h3", "h4"):
            self._out("\n\n## ")
        elif tag in ("h5", "h6"):
            self._out("\n\n")
        elif tag == "li":
            self._out("\n- ")
        elif tag in ("td", "th"):
            self._out(" | ")
        elif tag in self.BLOCK:
            self._out("\n\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
            return
        if tag in self.VOID:
            return
        if self._skip_n:
            self._skip_n -= tag == self._skip_tag
            return
        if tag in ("main", "article") and self._main:
            self._main -= 1
        if tag == "h1":
            self._in_h1 = False
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._out("\n\n")
        elif tag in self.BLOCK or tag == "li":
            self._out("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip_n:
            return
        text = re.sub(r"\s+", " ", data)
        if self._in_h1:
            self.h1 += text
        self._out(text)


def _tidy(text: str) -> str:
    lines = [ln.strip() for ln in text.replace("\xa0", " ").split("\n")]
    out, last = [], None
    for ln in lines:
        if ln in ("#", "##", "-", "|"):
            continue
        ln = re.sub(r"^(#{1,2})\s+", r"\1 ", ln).strip(" |")
        if ln and ln == last:  # repeated lines (e.g. a heading also used as a link)
            continue
        out.append(ln)
        last = ln if ln else last
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def read_html(url: str, data: bytes) -> dict:
    p = _PageParser()
    p.feed(data.decode("utf-8", "ignore"))
    p.close()
    main = _tidy("".join(p.main))
    body = main if len(main) >= 200 else _tidy("".join(p.all))
    title = re.sub(r"\s+", " ", p.title).strip() or re.sub(r"\s+", " ", p.h1).strip() or urlparse(url).path
    body = re.sub(r"^# .*$", lambda m: "## " + m.group(0)[2:], body, flags=re.M)  # one title per document
    text = f"# {title[:200]}\n\n{body}"
    if p.description and p.description not in body:
        text = f"# {title[:200]}\n\n{p.description}\n\n{body}"
    return {
        "title": title[:200],
        "text": text,
        "body_chars": len(body),
        "links": p.links,
        "noindex": p.noindex,
        "nofollow": p.nofollow,
        "canonical": p.canonical,
    }


def _sitemap_urls(client: httpx.Client, url: str, site: str, depth: int = 0) -> list[str]:
    try:
        page = fetch(client, url, site)
    except (SiteImportError, httpx.HTTPError):
        return []
    if page.status >= 400:
        return []
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", page.data.decode("utf-8", "ignore"), re.I)
    urls: list[str] = []
    for loc in locs[:2000]:
        loc = loc.replace("&amp;", "&")
        if loc.lower().endswith(".xml") and depth == 0:
            urls += _sitemap_urls(client, loc, site, 1)  # sitemap index → its sitemaps
        else:
            urls.append(loc)
    return urls


def _robots(client: httpx.Client, base: str, site: str) -> urllib.robotparser.RobotFileParser:
    rp = urllib.robotparser.RobotFileParser()
    try:
        page = fetch(client, urljoin(base, "/robots.txt"), site)
        if page.status >= 500:
            rp.disallow_all = True  # the convention: robots.txt unavailable because of an error → don't crawl
        elif page.status >= 400:
            rp.allow_all = True
        else:
            rp.parse(page.data.decode("utf-8", "ignore").splitlines())
    except (SiteImportError, httpx.HTTPError):
        rp.allow_all = True
    return rp


# ---------------- Running an import ----------------
def to_dict(job: SiteImport, with_details: bool = False) -> dict:
    d = {
        "id": job.id,
        "url": job.url,
        "max_pages": job.max_pages,
        "status": job.status,
        "pages_checked": job.pages_checked,
        "pages_added": job.pages_added,
        "pages_updated": job.pages_updated,
        "pages_skipped": job.pages_skipped,
        "error": job.error,
        "created_at": job.created_at.isoformat(),
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }
    if with_details:
        d["details"] = json.loads(job.details or "[]")
    return d


def start(db: Session, org: Organization, url: str, max_pages: int) -> SiteImport:
    url = normalize(url)
    if not own_site.is_own(url):
        check_public(url)
    expire_stale(db, org.id)
    running = db.scalars(select(SiteImport).where(SiteImport.org_id == org.id, SiteImport.status == "running")).first()
    if running:
        raise SiteImportError("An import is already running. Wait for it to finish.")
    if not imports_per_org.allow(str(org.id)):
        raise SiteImportError("Too many imports in the last hour. Try again later.")
    job = SiteImport(org_id=org.id, url=url, max_pages=max(1, min(max_pages, config.SITE_IMPORT_MAX_PAGES)))
    db.add(job)
    db.commit()
    db.refresh(job)
    if INLINE:
        run(job.id)
    else:
        _pool.submit(run, job.id)
    return job


def expire_stale(db: Session, org_id: int | None = None) -> None:
    """Imports still "running" well past the time limit were cut off by a restart: mark them stopped.
    (Only old ones, because another server process may be running a recent one right now.)"""
    cutoff = datetime.now(UTC) - timedelta(seconds=config.SITE_IMPORT_TIME_LIMIT_SECONDS + 120)
    q = select(SiteImport).where(SiteImport.status == "running", SiteImport.created_at < cutoff)
    if org_id is not None:
        q = q.where(SiteImport.org_id == org_id)
    jobs = db.scalars(q).all()
    for job in jobs:
        job.status, job.error = "failed", "Stopped because the server restarted. Run the import again."
        job.finished_at = datetime.now(UTC)
    if jobs:
        db.commit()


def _save(db: Session, org: Organization, url: str, title: str, text: str, ctype: str) -> str:
    """Store a page; replaces the earlier copy of the same address. Returns added / updated / unchanged."""
    old = db.scalars(select(Document).where(Document.org_id == org.id, Document.source_url == url)).all()
    name = re.sub(r"^https?://(www\.)?", "", url)[:300] or url[:300]
    if old and len(old) == 1 and old[0].chars == len(text):
        current = "\n".join(c.text for c in sorted(old[0].chunks, key=lambda c: c.position))
        new_pieces = "\n".join(p.text for p in ingest.chunk(name, text))
        if current == new_pieces:
            return "unchanged"
    for d in old:
        db.delete(d)
    if old:
        db.flush()
    documents.add_text(db, org, name, text, ctype, source_url=url)
    return "updated" if old else "added"


def run(job_id: int) -> None:  # noqa: C901 - one crawl loop, kept together for readability
    started = time.monotonic()
    details: list[dict] = []
    with session.SessionLocal() as db:
        job = db.get(SiteImport, job_id)
        if not job:
            return
        org = db.get(Organization, job.org_id)

        def note(url: str, result: str, title: str = "") -> None:
            details.append({"url": url, "result": result} | ({"title": title} if title else {}))
            if result in ("added", "updated", "unchanged"):
                job.pages_added += result == "added"
                job.pages_updated += result != "added"
            else:
                job.pages_skipped += 1
            job.details = json.dumps(details[-300:])
            db.commit()

        try:
            headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.5"}
            with httpx.Client(timeout=12, follow_redirects=False, headers=headers) as client:
                first = fetch(client, job.url)
                if first.status >= 400:
                    raise SiteImportError(f"The website answered with error {first.status}.")
                site = site_of(first.url)
                base = first.url
                robots = _robots(client, base, site)
                delay = max(config.SITE_IMPORT_DELAY_SECONDS, min(float(robots.crawl_delay(ROBOTS_AGENT) or 0), 5))

                queue: deque[str] = deque([normalize(first.url)])
                seen = {normalize(job.url), normalize(first.url)}
                maps = dict.fromkeys(normalize(m) for m in [urljoin(base, "/sitemap.xml"), *(robots.site_maps() or [])])
                for u in [s for sm in maps for s in _sitemap_urls(client, sm, site)]:
                    n = normalize(u)
                    if n not in seen and site_of(n) == site:
                        seen.add(n)
                        queue.append(n)
                hashes: set[str] = set()
                done: set[str] = set()  # pages already handled (a redirect can lead to one of them)
                kept = 0
                pending_first: Page | None = first

                while queue and kept < job.max_pages:
                    if time.monotonic() - started > config.SITE_IMPORT_TIME_LIMIT_SECONDS:
                        job.error = "Stopped at the time limit; run it again to continue."
                        break
                    if job.pages_checked >= job.max_pages * 4:
                        break
                    url = queue.popleft()
                    if url in done:  # reached earlier through a redirect
                        continue
                    if not robots.can_fetch(ROBOTS_AGENT, url):
                        note(url, "skipped: blocked by the site's robots.txt")
                        continue
                    job.pages_checked += 1
                    try:
                        if pending_first is not None:
                            page, pending_first = pending_first, None
                        else:
                            time.sleep(delay)
                            page = fetch(client, url, site)
                    except SiteImportError as e:
                        note(url, f"skipped: {e}")
                        continue
                    except httpx.HTTPError:
                        note(url, "skipped: couldn't load (timeout or connection error)")
                        continue
                    if page.status >= 400:
                        note(url, f"skipped: error {page.status}")
                        continue
                    page_url = normalize(page.url)
                    if page_url != url:
                        if page_url in done:
                            note(url, f"skipped: same page as {page_url}")
                            continue
                        seen.add(page_url)
                    done.add(page_url)
                    if page.is_pdf:
                        try:
                            text = ingest.extract_text("page.pdf", page.data)
                        except Exception:  # noqa: BLE001 - broken PDF
                            note(url, "skipped: couldn't read this PDF")
                            continue
                        title = urlparse(page_url).path.rsplit("/", 1)[-1]
                        text = f"# {title}\n\n{text}"
                        body_chars, links, noindex, nofollow = len(text), [], False, True
                        ctype = "application/pdf"
                    elif page.is_html:
                        info = read_html(page_url, page.data)
                        title, text, body_chars = info["title"], info["text"], info["body_chars"]
                        links, noindex, nofollow = info["links"], info["noindex"], info["nofollow"]
                        ctype = "text/html"
                    else:
                        note(url, "skipped: not a web page or PDF")
                        continue
                    if not nofollow:
                        for href in links:
                            href = href.strip()
                            if href.lower().startswith(("mailto:", "tel:", "javascript:", "#", "data:")):
                                continue
                            n = normalize(urljoin(page_url, href))
                            p = urlparse(n)
                            if (
                                n in seen
                                or p.scheme not in ("http", "https")
                                or site_of(n) != site
                                or p.query
                                or SKIP_EXT.search(p.path)
                            ):
                                continue
                            seen.add(n)
                            queue.append(n)
                    if noindex:
                        note(page_url, "skipped: the page asks not to be indexed")
                        continue
                    if body_chars < MIN_TEXT:
                        note(page_url, "skipped: almost no text (the page may need JavaScript)")
                        continue
                    digest = hashlib.sha256(re.sub(r"\s+", " ", text).encode()).hexdigest()
                    if digest in hashes:
                        note(page_url, "skipped: same text as another page")
                        continue
                    hashes.add(digest)
                    try:
                        result = _save(db, org, page_url, title, text, ctype)
                    except documents.EmptyDocumentError:
                        db.rollback()
                        note(page_url, "skipped: no readable text")
                        continue
                    kept += 1
                    note(page_url, result, title)
                if queue and kept >= job.max_pages and not job.error:
                    job.error = f"Reached the limit of {job.max_pages} pages; some pages were not imported."
            job.status = "done" if (job.pages_added + job.pages_updated) else "failed"
            if job.status == "failed" and not job.error:
                job.error = "No pages with readable text were found. "
                job.error += "If the site is built with JavaScript, upload files instead."
        except SiteImportError as e:
            job.status, job.error = "failed", str(e)
        except httpx.HTTPError:
            job.status, job.error = "failed", "Couldn't reach the website (timeout or connection error)."
        except Exception:  # noqa: BLE001
            log.exception("website import %s failed", job_id)
            db.rollback()
            job = db.get(SiteImport, job_id)
            job.status, job.error = "failed", "Something went wrong while importing. Try again."
        job.details = json.dumps(details[-300:])
        job.finished_at = datetime.now(UTC)
        db.commit()
