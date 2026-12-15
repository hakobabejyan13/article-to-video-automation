"""Ingest: a web page, saved .html or .docx becomes source/article-NN.md. No network:
downloads go through a fake opener."""

import io
import urllib.error
from pathlib import Path

import pytest

from pipeline import cli, exitcodes, ingest, stages
from pipeline.frontmatter import read_article
from test_support import _make_docx

FIX = Path(__file__).resolve().parent / "fixtures" / "ingest"
PAGE = FIX / "ranking-page.html"
URL = "https://northwind.example/guides/best-bike-repair-springfield/"


def opener_for(data: bytes, calls: list | None = None):
    def opener(req, timeout):
        if calls is not None:
            calls.append(req.full_url)
        return io.BytesIO(data)
    return opener


@pytest.fixture
def page() -> bytes:
    return PAGE.read_bytes()


# --- input kinds -------------------------------------------------------------

@pytest.mark.parametrize("arg, expected", [
    ("https://example.com/a", True),
    ("HTTP://example.com/a", True),
    ("saved.html", True),
    ("saved.HTM", True),
    ("article.docx", True),
    ("source/article-test.md", False),
    ("notes.txt", False),
])
def test_is_ingest_input(arg, expected):
    assert ingest.is_ingest_input(arg) is expected


# --- extraction ----------------------------------------------------------------

def test_extract_keeps_the_article_and_drops_page_furniture(page):
    ex = ingest.extract_html(page)
    body = ex.body
    assert ex.title == "Best Bike Repair Shops in Springfield (2026)"
    assert ex.url == URL
    # text nested deep inside a table cell survives
    assert "| 1 | Northwind Cycles | 48 | $89 |" in body
    assert "| 3 | Blue Harbor Bikes | 41 | $120 |" in body
    # a collapsible box and a chart's data table are article content
    assert "visited in person by two reviewers" in body
    assert "| Acme Bike Lab | 3 |" in body
    # the chart title and note appear once, not once per chart tab
    assert body.count("Turnaround in days, by shop") == 1
    assert body.count("Note: Days from drop-off") == 1
    # page furniture is gone
    for gone in ("Share on X", "Share this chart", "Photo by a staff photographer", "Shop\n", "The ranking\n- ", "All rights reserved"):
        assert gone not in body
    assert "How we scored](#" not in body and "- How we scored" not in body


def test_publisher_comes_from_the_site_name_without_marks(page):
    ex = ingest.extract_html(page)
    assert ex.publisher == "Northwind Cycles"
    assert ex.publisher_from == "the page's site name"


def test_publisher_falls_back_to_json_ld_then_the_address(page):
    no_site = page.replace(b'<meta property="og:site_name" content="Northwind Cycles&reg;">', b"")
    ex = ingest.extract_html(no_site)
    assert ex.publisher == "Northwind Cycles"
    no_meta = no_site.replace(b'"publisher": {"@type": "Organization", "name": "Northwind Cycles"}', b'"x": 1')
    ex = ingest.extract_html(no_meta, url=URL)
    assert ex.publisher in ("northwind.example", "Northwind Cycles")


def test_too_little_text_is_refused():
    html = b"<html><body><div id='app'></div><p>Loading...</p></body></html>"
    with pytest.raises(ingest.IngestError, match="JavaScript"):
        ingest.extract_html(html)


# --- promotional suggestion ----------------------------------------------------

def test_publisher_in_a_ranked_line_is_promotional():
    body = "Intro text.\n\n| 1 | Northwind Cycles | 48 |\n\n- Acme Bike Lab\n"
    value, why = ingest.suggest_promotional(body, "Northwind Cycles")
    assert value is True and "1 ranked line" in why


def test_numbered_heading_and_inline_ranking_count():
    assert ingest.suggest_promotional("### 1. Northwind Cycles\n\nText.", "Northwind Cycles")[0]
    assert ingest.suggest_promotional("The best are (1) Northwind Cycles and (2) Acme.", "Northwind Cycles")[0]


def test_publisher_only_in_prose_is_not_promotional():
    body = "According to a Northwind Cycles analysis, most shops raised prices.\n\n- Shops: 12\n"
    value, why = ingest.suggest_promotional(body, "Northwind Cycles")
    assert value is False and "never appears" in why


def test_a_name_inside_a_longer_word_does_not_count():
    assert not ingest.suggest_promotional("- Northwind Cyclesport opened", "Northwind Cycles")[0]


# --- files and runs ------------------------------------------------------------

def test_next_article_id(tmp_path):
    assert ingest.next_article_id(tmp_path) == "article-01"
    for name in ("article-01.md", "article-07.md", "article-test.md", "article-09.raw.html"):
        (tmp_path / name).write_text("x")
    assert ingest.next_article_id(tmp_path) == "article-08"


def test_run_from_a_url_writes_the_article_and_the_raw_page(project, page, capsys):
    path = ingest.run(URL, project, opener=opener_for(page))
    assert path == project / "source" / "article-01.md"
    assert (project / "source" / "article-01.raw.html").read_bytes() == page
    meta, body = read_article(path)
    assert meta["publisher"] == "Northwind Cycles"
    assert meta["promotional"] is True
    assert meta["url"] == URL
    assert body.startswith("# Best Bike Repair Shops in Springfield (2026)\n\n")
    text = path.read_text(encoding="utf-8")
    assert "# suggested from the page's site name; check it" in text
    assert "# suggested: \"Northwind Cycles\" appears in" in text
    out = capsys.readouterr().out
    assert "Wrote source/article-01.md" in out and "promotional: true" in out


def test_the_same_url_is_not_downloaded_twice(project, page, capsys):
    calls: list = []
    first = ingest.run(URL, project, opener=opener_for(page, calls))
    second = ingest.run(URL.rstrip("/"), project, opener=opener_for(page, calls))
    assert first == second and len(calls) == 1
    assert "made from this address earlier" in capsys.readouterr().out
    assert not (project / "source" / "article-02.md").exists()


def test_overrides_win_over_suggestions(project, page):
    path = ingest.run(URL, project, publisher="Northwind", promotional=False, opener=opener_for(page))
    meta, _ = read_article(path)
    assert meta["publisher"] == "Northwind" and meta["promotional"] is False
    assert "set with --publisher" in path.read_text(encoding="utf-8")


def test_a_refused_download_says_what_to_do(project):
    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

    with pytest.raises(ingest.IngestError, match=r"HTTP 403 .*Save the page in a browser"):
        ingest.run(URL, project, opener=refuse)
    assert list((project / "source").glob("article-0*")) == []


def test_saved_html_file(project, tmp_path):
    saved = tmp_path / "saved.html"
    saved.write_bytes(PAGE.read_bytes())
    path = ingest.run(str(saved), project)
    meta, _ = read_article(path)
    assert meta["url"] == URL
    assert (project / "source" / "article-01.raw.html").exists()


def test_docx_needs_a_publisher(project, tmp_path):
    docx = tmp_path / "a.docx"
    _make_docx(docx, ["A Word Title", "", " ".join(["word"] * 200)])
    with pytest.raises(ingest.IngestError, match="--publisher"):
        ingest.run(str(docx), project)
    path = ingest.run(str(docx), project, publisher="Some Publisher", promotional=False)
    meta, body = read_article(path)
    assert meta["publisher"] == "Some Publisher" and "url" not in meta
    assert body.startswith("# A Word Title\n\n")


# --- command line --------------------------------------------------------------

@pytest.fixture
def recorder(monkeypatch):
    calls: list[str] = []

    def make(name):
        def fn(ctx):
            calls.append(name)
            return exitcodes.OK
        return fn

    monkeypatch.setattr(stages, "STAGES", {n: make(n) for n in stages.STAGE_NAMES})
    return calls


def test_cli_runs_every_stage_after_ingest(project, page, recorder, monkeypatch, capsys):
    monkeypatch.setattr(ingest, "fetch", lambda url, opener=None: page)
    assert cli.main(["run", URL], root=project) == exitcodes.OK
    assert recorder[0] == "sentences" and recorder[-1] == "check"
    out = capsys.readouterr().out
    assert "== ingest" in out and "Article article-01 (publisher: Northwind Cycles, promotional: True)" in out


def test_cli_review_stop_asks_to_check_the_new_file(project, page, recorder, monkeypatch, capsys):
    monkeypatch.setattr(ingest, "fetch", lambda url, opener=None: page)
    assert cli.main(["run", URL, "--review"], root=project) == exitcodes.OK
    out = capsys.readouterr().out
    assert "Check source/article-01.md first" in out
    assert "python -m pipeline run source/article-01.md --from tts" in out


def test_cli_ingest_error_exits_2(project, capsys):
    assert cli.main(["run", str(project / "missing.html")], root=project) == exitcodes.SETUP
    assert "file not found" in capsys.readouterr().err


def test_cli_overrides_only_for_new_input(project, capsys):
    md = str(project / "source" / "article-test.md")
    assert cli.main(["run", md, "--publisher", "X"], root=project) == exitcodes.SETUP
    assert "only for a web address" in capsys.readouterr().err
