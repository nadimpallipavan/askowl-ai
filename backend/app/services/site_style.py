"""Match my website: read a business's homepage and suggest the chat's colour and logo from its design.

Colour, best signal first:
1. <meta name="theme-color"> (the colour the site itself chose for phones' browser bars);
2. brand variables in its CSS (--primary, --brand, --accent, --color-primary…);
3. the most used strong colour on buttons and links in the page and its first stylesheets.
Greys, near-white and near-black are skipped. A colour too light for white text is darkened until the
chat's white header text is easy to read (WCAG contrast 4.5:1).

Logo: the apple-touch-icon (square, made for this), an <img> whose class, id, alt or file name says
"logo", then og:image. Only PNG, JPEG or WebP up to 300 KB are used (never SVG), checked by logo.save.

Every address is checked the same way as website imports: public internet only, each redirect checked.
"""

import colorsys
import re
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx

from app.services import logo, site_import

MAX_CSS = 3
_HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_RGB = re.compile(r"rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})")
_BRAND_VAR = re.compile(
    r"--(?:[\w-]*?)(?:primary|brand|accent|theme|main)(?:[\w-]*?)\s*:\s*(#[0-9a-fA-F]{3,6}\b|rgba?\([^)]*\))", re.I
)
_BUTTONISH = re.compile(
    r"(?:^|[\s,{}])(?:a|button|\.btn[\w-]*|\.button[\w-]*|\.cta[\w-]*|header|nav)[^{]*\{([^}]*)\}", re.I
)


class StyleError(ValueError):
    pass


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.theme, self.css, self.inline_css, self.styles = "", [], [], []
        self.touch_icon, self.logo_imgs, self.og_image = "", [], ""
        self._in_style = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("theme-color", "msapplication-tilecolor") and not self.theme:
                self.theme = a.get("content", "")
            elif name == "og:image" and not self.og_image:
                self.og_image = a.get("content", "")
        elif tag == "link":
            rel = a.get("rel", "").lower()
            if "stylesheet" in rel and a.get("href"):
                self.css.append(a["href"])
            elif "apple-touch-icon" in rel and a.get("href") and not self.touch_icon:
                self.touch_icon = a["href"]
        elif tag == "img":
            hint = " ".join(a.get(k, "") for k in ("class", "id", "alt", "src")).lower()
            if "logo" in hint and a.get("src"):
                self.logo_imgs.append(a["src"])
        elif tag == "style":
            self._in_style = True
        if a.get("style"):
            self.styles.append(a["style"])

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_style:
            self.inline_css.append(data)


def _rgb(value: str) -> tuple[int, int, int] | None:
    value = value.strip()
    m = _HEX.search(value)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    m = _RGB.search(value)
    if m:
        r, g, b = (min(255, int(x)) for x in m.groups())
        return r, g, b
    return None


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def _is_brandish(rgb: tuple[int, int, int]) -> bool:
    """A real colour: not grey, not almost white, not almost black."""
    h, light, sat = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    return sat >= 0.28 and 0.12 <= light <= 0.88 and max(rgb) - min(rgb) >= 40


def _luminance(rgb: tuple[int, int, int]) -> float:
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def readable(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """Darken until white text on it reaches 4.5:1 contrast (the chat header has white text)."""
    h, light, sat = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    for _ in range(30):
        cur = tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, light, sat))
        if 1.05 / (_luminance(cur) + 0.05) >= 4.5:
            return cur
        light = max(0.0, light - 0.03)
    return tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, light, sat))


def pick_color(theme: str, css_texts: list[str], inline_styles: list[str]) -> tuple[str, str] | None:
    """(hex colour, where it came from) or None."""
    rgb = _rgb(theme) if theme else None
    if rgb and _is_brandish(rgb):
        return _hex(readable(rgb)), "theme"
    css = "\n".join(css_texts)
    brand = [c for c in (_rgb(m) for m in _BRAND_VAR.findall(css)) if c and _is_brandish(c)]
    if brand:
        return _hex(readable(Counter(brand).most_common(1)[0][0])), "brand"
    votes: Counter = Counter()
    for block in _BUTTONISH.findall(css):  # buttons and links count three times
        for m in re.finditer(r"(?:background(?:-color)?|color|border-color)\s*:\s*([^;]+)", block):
            c = _rgb(m.group(1))
            if c and _is_brandish(c):
                votes[c] += 3
    for text in [css, *inline_styles]:
        for m in re.finditer(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b|rgba?\([^)]*\)", text):
            c = _rgb(m.group(0))
            if c and _is_brandish(c):
                votes[c] += 1
    if not votes:
        return None
    return _hex(readable(votes.most_common(1)[0][0])), "page"


def _get(client: httpx.Client, url: str, limit: int) -> bytes | None:
    try:
        page = site_import.fetch(client, url)
    except (site_import.SiteImportError, httpx.HTTPError):
        return None
    return page.data[:limit] if page.status < 400 else None


def suggest(url: str) -> dict:
    """{"url", "color", "color_from", "logo_url"} for the business's homepage. Nothing is changed."""
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    headers = {"User-Agent": site_import.USER_AGENT, "Accept": "text/html,*/*;q=0.5"}
    try:
        with httpx.Client(timeout=10, follow_redirects=False, headers=headers) as client:
            page = site_import.fetch(client, url)
            if page.status >= 400 or not page.is_html:
                raise StyleError("That website didn't open. Check the address.")
            html = page.data.decode("utf-8", "ignore")
            p = _Page()
            p.feed(html)
            css = list(p.inline_css)
            for href in p.css[:MAX_CSS]:
                data = _get(client, urljoin(page.url, href), 400_000)
                if data:
                    css.append(data.decode("utf-8", "ignore"))
            color = pick_color(p.theme, css, p.styles)
            found_logo = ""
            for cand in [p.touch_icon, *p.logo_imgs[:3], p.og_image]:
                if not cand:
                    continue
                data = _get(client, urljoin(page.url, cand), logo.MAX_BYTES + 1)
                if data and len(data) <= logo.MAX_BYTES:
                    try:
                        logo.kind(data)
                    except logo.LogoError:
                        continue
                    found_logo = urljoin(page.url, cand)
                    break
    except site_import.SiteImportError as e:
        raise StyleError(str(e)) from e
    except httpx.HTTPError as e:
        raise StyleError("That website didn't open. Check the address.") from e
    return {"url": page.url, "color": color[0] if color else "", "color_from": color[1] if color else "",
            "logo_url": found_logo}  # fmt: skip


def fetch_logo(url: str) -> bytes:
    """The logo picked by suggest(), downloaded again with the same checks (for "Use it")."""
    headers = {"User-Agent": site_import.USER_AGENT}
    with httpx.Client(timeout=10, follow_redirects=False, headers=headers) as client:
        data = _get(client, url, logo.MAX_BYTES + 1)
    if not data or len(data) > logo.MAX_BYTES:
        raise StyleError("Couldn't download that logo. Upload it yourself instead.")
    logo.kind(data)
    return data
