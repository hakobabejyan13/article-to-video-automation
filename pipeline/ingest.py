"""`ingest`: turn a web page (URL or saved .html) or a Word file into source/article-NN.md.

    python -m pipeline run https://example.com/some-article
    python -m pipeline run saved-page.html
    python -m pipeline run article.docx --publisher "<name as written in the article>"

What it writes:
- `source/article-NN.md`: front matter plus the article text in Markdown (headings,
  paragraphs, lists, tables). NN is the next free number in source/.
- `source/article-NN.raw.html`: the page exactly as downloaded (web input only).

The front matter values are suggestions, marked as such in the file:
- `publisher` comes from the page's own metadata (og:site_name, JSON-LD), else the
  web address. `--publisher` overrides it.
- `promotional` is true when the publisher's name appears in a ranked line of the
  article (a list item, a table row or a numbered heading), the sign of a page that
  ranks its own publisher. `--promotional true|false` overrides it.
A person should check both, and the text, at the review stop (`--review`).

A URL that is already in the front matter of a file in source/ is not downloaded
again: that file is used, so `run <url> --from tts` continues an earlier run.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) article-to-video"
TIMEOUT_S = 30
MIN_WORDS = 150
WEB_SUFFIXES = (".html", ".htm")
DOCX_SUFFIX = ".docx"

# Elements that never hold article text.
_DROP_TAGS = ("script", "style", "noscript", "nav", "button", "form", "dialog", "svg", "iframe")
# Class or id words of share bars, pop-ups and similar page furniture.
_DROP_CLASS = re.compile(r"(^|[\s_-])(share|sharing|social|modal|popup|newsletter|subscribe)($|[\s_-])", re.I)
_BLOCK_TAGS = {"p", "div", "section", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
               "figure", "details", "blockquote", "pre"}


class IngestError(Exception):
    """Ingest cannot go on; the message says what the person can do."""


@dataclass
class Extracted:
    title: str
    body: str            # Markdown, title not included
    publisher: str
    publisher_from: str  # where the publisher name came from
    url: str


def is_ingest_input(arg: str) -> bool:
    """True for a web address or a .html, .htm or .docx file."""
    if re.match(r"https?://", arg, re.I):
        return True
    return Path(arg).suffix.lower() in WEB_SUFFIXES + (DOCX_SUFFIX,)


# --- download ---------------------------------------------------------------

def fetch(url: str, opener: Callable | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"})
    open_url = opener or urllib.request.urlopen
    host = urlparse(url).netloc
    save_hint = ("Save the page in a browser (Ctrl+S, \"Webpage, HTML only\") and run "
                 "the pipeline with that .html file instead.")
    try:
        with open_url(req, timeout=TIMEOUT_S) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise IngestError(f"HTTP {exc.code} from {host}: the site refused the download. {save_hint}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise IngestError(f"could not download {url}: {reason}") from None


# --- HTML to Markdown -------------------------------------------------------

def _strip_attrs(el) -> None:
    for key in ("class", "id", "style"):
        el.attrib.pop(key, None)


def clean_html(raw: bytes | str) -> str:
    """Prepare a page for the text extractor.

    The extractor skips collapsible boxes (<details>) and figures, but articles keep
    real content there: a data table under a chart, an "About this research" box.
    Those become plain blocks. Photo figures (an image and a caption, no table) and
    page furniture (share bars, pop-ups, buttons) are dropped.
    """
    import lxml.html

    doc = lxml.html.fromstring(raw)
    for el in list(doc.iter(*_DROP_TAGS)):
        if el.getparent() is not None:
            el.drop_tree()
    for el in list(doc.iter()):
        if not isinstance(el.tag, str) or el.getparent() is None:
            continue
        marks = f"{el.get('class', '')} {el.get('id', '')}"
        if _DROP_CLASS.search(marks):
            el.drop_tree()
    # Table cells become plain text: the extractor loses text nested in a <div> inside
    # a cell (for example a company name inside a link inside a flex box).
    for cell in doc.iter("td", "th"):
        text = " ".join(cell.text_content().split())
        for child in list(cell):
            cell.remove(child)
        cell.text = text
    # Table-of-contents lists: every link points inside the page.
    for lst in list(doc.iter("ul", "ol")):
        links = lst.findall(".//a")
        if links and all((a.get("href") or "").startswith("#") for a in links):
            text = " ".join(lst.text_content().split())
            if text == " ".join(" ".join(a.text_content() for a in links).split()):
                prev = lst.getprevious()
                if prev is not None and len(prev.text_content().split()) <= 4 and len(prev) <= 1:
                    prev.drop_tree()
                lst.drop_tree()
    for fig in list(doc.iter("figure")):
        if fig.getparent() is None:
            continue
        if fig.find(".//table") is None and fig.find(".//img") is not None:
            fig.drop_tree()
    for box in list(doc.iter("details", "figure")):
        if box.getparent() is None:
            continue
        # A chart shows its title and notes twice (picture tab and table tab): keep
        # the last copy of each text block inside the same box, the one next to the
        # data table (a table left without its title is dropped by the extractor).
        seen: set[str] = set()
        for el in reversed(list(box.iter("p", "div", "h2", "h3", "h4", "h5", "h6"))):
            if el.getparent() is None or any(isinstance(c.tag, str) and c.tag in _BLOCK_TAGS for c in el):
                continue
            key = " ".join(el.text_content().split())
            if key in seen:
                el.drop_tree()
            elif key:
                seen.add(key)
        for el in box.iter():
            _strip_attrs(el)
            # A text-only div (a chart title, a note) becomes a paragraph.
            if el.tag == "div" and (el.text or "").strip() and not any(
                isinstance(c.tag, str) and c.tag in _BLOCK_TAGS for c in el
            ):
                el.tag = "p"
        # Wrappers between the box and the article body (they hold no paragraph).
        parent = box.getparent()
        while parent is not None and parent.tag in ("div", "section", "figure") and parent.find("p") is None:
            _strip_attrs(parent)
            parent = parent.getparent()
    for el in doc.iter("details", "figure", "figcaption", "summary"):
        el.tag = {"details": "div", "figure": "div", "figcaption": "p", "summary": "h3"}[el.tag]
    return lxml.html.tostring(doc, encoding="unicode")


def _clean_name(name: str) -> str:
    name = re.sub(r"[®™©�]", "", name or "")
    return " ".join(name.split()).strip(" -|")


def _publisher_from_jsonld(html: str) -> str:
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                pub = item.get("publisher")
                if isinstance(pub, dict) and isinstance(pub.get("name"), str):
                    return pub["name"]
                stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
    return ""


def _host_name(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def extract_html(raw: bytes, url: str = "") -> Extracted:
    import trafilatura

    html = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    meta = trafilatura.extract_metadata(html, default_url=url or None)
    body = trafilatura.extract(
        clean_html(raw),
        url=url or None,
        output_format="markdown",
        include_tables=True,
        include_comments=False,
        include_images=False,
        include_links=False,
        include_formatting=True,
    )
    words = len((body or "").split())
    if words < MIN_WORDS:
        raise IngestError(
            f"only {words} words of article text found. The page may build its text with "
            "JavaScript or sit behind a login. Open it in a browser, save it "
            "(Ctrl+S, \"Webpage, Complete\") and run the pipeline with that .html file, "
            "or copy the text into source/article-XX.md by hand."
        )
    page_url = (meta.url if meta and meta.url else "") or url
    publisher, source = "", ""
    for value, where in ((meta.sitename if meta else "", "the page's site name"),
                         (_publisher_from_jsonld(html), "the page's JSON-LD publisher")):
        value = _clean_name(value)
        if value and "." not in value:  # a bare domain is a poor name; try the next source
            publisher, source = value, where
            break
    if not publisher and page_url:
        publisher, source = _host_name(page_url), "the web address"
    title = _clean_name(meta.title if meta else "")
    return Extracted(title=title, body=_tidy(body), publisher=publisher, publisher_from=source, url=page_url)


def extract_docx(path: Path) -> Extracted:
    from pipeline.tools import docx_text

    paras = [p.strip() for p in docx_text.paragraphs(path)]
    paras = [p for p in paras if p]
    if not paras:
        raise IngestError(f"{path.name} has no text")
    title, rest = paras[0], paras[1:]
    body = "\n\n".join(rest)
    if len(body.split()) < MIN_WORDS:
        raise IngestError(f"{path.name} has only {len(body.split())} words of text")
    return Extracted(title=title, body=_tidy(body), publisher="", publisher_from="", url="")


def _tidy(md: str) -> str:
    md = md.replace("\r\n", "\n")
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip() + "\n"


# --- promotional suggestion -------------------------------------------------

_RANKED_LINE = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\|.*\||#{1,6}\s+\d+[.)]?\s)")


def suggest_promotional(body: str, publisher: str) -> tuple[bool, str]:
    """Does the article rank or list its own publisher? Returns (value, reason)."""
    name = publisher.strip()
    if not name or "." in name:
        return False, "no publisher name to look for"
    pattern = re.compile(r"(?<![\w])" + re.escape(name) + r"(?![\w])", re.I)
    ranked = [ln for ln in body.splitlines() if _RANKED_LINE.match(ln) and pattern.search(ln)]
    inline = re.search(r"\(1\)\s*" + re.escape(name), body, re.I)
    if ranked or inline:
        n = len(ranked) + (1 if inline and not ranked else 0)
        return True, f'"{name}" appears in {n} ranked line(s): a list item, table row or numbered heading'
    return False, f'"{name}" never appears in a ranked line (list item, table row or numbered heading)'


# --- files --------------------------------------------------------------------

def next_article_id(source_dir: Path) -> str:
    nums = [int(m.group(1)) for p in source_dir.glob("article-*.md")
            if (m := re.fullmatch(r"article-(\d+)", p.stem))]
    return f"article-{(max(nums) + 1) if nums else 1:02d}"


def find_by_url(source_dir: Path, url: str) -> Path | None:
    from pipeline.frontmatter import FrontMatterError, split_bytes

    import yaml

    want = url.rstrip("/")
    for path in sorted(source_dir.glob("*.md")):
        try:
            block, _ = split_bytes(path.read_bytes())
            meta = yaml.safe_load(block.decode("utf-8")) if block else None
        except (FrontMatterError, yaml.YAMLError, UnicodeDecodeError):
            continue
        if isinstance(meta, dict) and str(meta.get("url") or "").rstrip("/") == want:
            return path
    return None


def render_article(ex: Extracted, publisher: str, publisher_note: str,
                   promotional: bool, promotional_note: str) -> str:
    lines = ["---",
             f"publisher: {json.dumps(publisher, ensure_ascii=False)}  # {publisher_note}",
             f"promotional: {'true' if promotional else 'false'}  # {promotional_note}"]
    if ex.url:
        lines.append(f"url: {ex.url}")
    lines.append("---")
    title = f"# {ex.title}\n\n" if ex.title and not ex.body.lstrip().startswith("# ") else ""
    return "\n".join(lines) + "\n" + title + ex.body


def run(arg: str, root: Path, publisher: str | None = None, promotional: bool | None = None,
        opener: Callable | None = None) -> Path:
    """Make (or find) the article file for `arg` and return its path."""
    source_dir = root / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    raw: bytes | None = None

    if re.match(r"https?://", arg, re.I):
        existing = find_by_url(source_dir, arg)
        if existing:
            print(f"Using {existing.relative_to(root).as_posix()} (made from this address earlier)")
            return existing
        print(f"Downloading {arg}")
        raw = fetch(arg, opener)
        ex = extract_html(raw, url=arg)
    else:
        path = Path(arg)
        if not path.is_absolute():
            path = Path.cwd() / path
        if not path.is_file():
            raise IngestError(f"file not found: {arg}")
        if path.suffix.lower() == DOCX_SUFFIX:
            ex = extract_docx(path)
        else:
            raw = path.read_bytes()
            ex = extract_html(raw)
            if ex.url:
                existing = find_by_url(source_dir, ex.url)
                if existing:
                    print(f"Using {existing.relative_to(root).as_posix()} (made from this page earlier)")
                    return existing

    if publisher:
        pub, pub_note = publisher.strip(), "set with --publisher"
    elif ex.publisher:
        pub, pub_note = ex.publisher, f"suggested from {ex.publisher_from}; check it"
    else:
        raise IngestError('no publisher name found. Run again with --publisher "<name as written in the article>"')
    if promotional is not None:
        promo, promo_note = promotional, "set with --promotional"
    else:
        promo, why = suggest_promotional(ex.body, pub)
        promo_note = f"suggested: {why}; check it"

    article_id = next_article_id(source_dir)
    article = source_dir / f"{article_id}.md"
    if raw is not None:
        (source_dir / f"{article_id}.raw.html").write_bytes(raw)
    article.write_bytes(render_article(ex, pub, pub_note, promo, promo_note).encode("utf-8"))
    words = len(ex.body.split())
    print(f"Wrote {article.relative_to(root).as_posix()}: {words} words")
    print(f"  publisher: {pub} ({pub_note})")
    print(f"  promotional: {'true' if promo else 'false'} ({promo_note})")
    return article
