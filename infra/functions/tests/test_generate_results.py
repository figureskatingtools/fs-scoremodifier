"""POST /api/generate_results and GET /api/parse_index."""

import json

import pytest

from conftest import TEST_PLATFORM_ID, call, make_request, page_texts

import function_app as fa
from scoremodifier import index_meta
from scoremodifier.extract import extract_results
from scoremodifier.model import PageStyle, ResultsMeta, TeamResult
from scoremodifier.results_html import render_results_html

INDEX_HTML = """<html><head><title>Test Cup 2026</title></head><body>
<table><tr><td class="caption3">Pori / PML</td></tr>
<tr><td class="caption3">Isomäen Jäähalli, Pori</td></tr>
<tr><td class="caption3">19.09.2026</td></tr></table>
<table>
<tr><td class="CellLeft"><a href="CAT001RS.htm">Tulokkaat L1</a></td><td>Final</td></tr>
<tr><td class="CellLeft"><a href="CAT002RS.htm">SM-Noviisit</a></td><td>Final</td></tr>
<tr><td class="CellLeft"><a href="CAT003RS.htm">Noviisit L1</a></td><td>Final</td></tr>
</table></body></html>"""


# The same competition on a site that uses the modern template
# (StylesNew.css + fsm-modern.js): the markup of a real event page, cut down.
MODERN_INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>Test Cup 2026 &#xE4;</title>
    <meta name="description" content="Event results for Test Cup 2026">
    <meta name="generator" content="FS Manager by Swiss Timing, Ltd. Modernized by Figureskatingtools.com">
    <link href="../StylesNew.css" rel="stylesheet" type="text/css" media="screen">
    <script src="../fsm-modern.js" defer></script>
</head>
<body class="PageBody">
    <table class="MainTab" border="0" cellpadding="0" cellspacing="0">
<tr><td><a href="https://club.example/cup?a=1&amp;b=2"><img class="fsm-banner" src="evt_header.jpg" alt="Competition banner" width="1200" height="120"></a></td></tr>
<tr class="fsm-sec-info">
    <td>
        <div class="fsm-info">
            <div>
                <h1 class="fsm-title"></h1>
                <div class="fsm-where">
                    <span class="fsm-dates">19.09.2026 &ndash; 20.09.2026
                    </span>
                    <span>Isom&#xE4;en J&#xE4;&#xE4;halli</span>
                    <span>PML, Pori</span>
                </div>
            </div>
            <div class="fsm-docs"><a href="Schedule.pdf" target="_blank">Competition Schedule (pdf)</a></div>
        </div>
    </td>
</tr>
<tr class="fsm-sec-categories">
    <td>
        <div class="fsm-program fsm-categories">
                <section class="fsm-catgroup Line1White" data-cat="1" data-entries="CAT001EN.htm" data-result="CAT001RS.htm">
                    <div class="fsm-cathead">
                        <h3 class="fsm-catname">Tulokkaat L1</h3>
                        <div class="fsm-catactions">
                            <a class="fsm-pill" href="CAT001EN.htm" data-icon="entries">Entries</a>
                            <a class="fsm-pill" href="CAT001RS.htm" data-icon="category">Overall result</a>
                        </div>
                    </div>
                        <div class="fsm-seg Line1White" data-seg="SEG001.htm" data-judges="SEG001OF.htm">
                            <div class="fsm-segname">Free Skating</div>
                            <div class="fsm-links">
                                <a class="fsm-reslink" href="SEG001.htm" data-icon="results">Starting order / Results</a>
                                <span class="fsm-pdf"><a href=FSKX_StartListwithTimes.pdf target=&quot;_blank&quot; data-icon="pdf">Start list (pdf)</a></span>
                            </div>
                        </div>
                </section>
                <section class="fsm-catgroup Line1Red" data-cat="1" data-entries="CAT002EN.htm" data-result="CAT002RS.htm">
                    <div class="fsm-cathead">
                        <h3 class="fsm-catname">SM-Noviisit Tyt&#xF6;t </h3>
                    </div>
                        <div class="fsm-seg Line1Red" data-seg="SEG002.htm"><div class="fsm-segname">Short Program</div></div>
                        <div class="fsm-seg Line1Red" data-seg="SEG003.htm"><div class="fsm-segname">Free Skating</div></div>
                </section>
                <section class="fsm-catgroup Line1Blue" data-cat="1" data-entries="CAT003EN.htm" data-result="CAT003RS.htm">
                    <div class="fsm-cathead"><h3 class="fsm-catname">Noviisit L1</h3></div>
                </section>
        </div>
    </td>
</tr>
<tr class="fsm-sec-schedule">
    <td>
            <div class="fsm-day" data-date="19.09.2026">
                <table>
                        <tr class="Line1White" data-date="19.09.2026" data-time="9:00:00" data-seg="SEG001.htm">
                            <td class="fsm-time">9:00:00</td>
                            <td class="CellLeft"><span class="fsm-dot"></span><span class="fsm-cat">Tulokkaat L1</span></td>
                            <td class="CellLeft fsm-segname"><a href="SEG001.htm">Free Skating</a></td>
                        </tr>
                </table>
            </div>
    </td>
</tr>
<tr class="fsm-sec-footer">
    <td>
        <footer class="fsm-footer">
            <nav>
                <a href="index.htm">Event page</a>
                <a href="javascript:history.go(-1)">Back</a>
                <a href="https://club.example/cup?a=1&amp;b=2">Competition home page</a>
                <a href='mailto:results@club.example'>Contact result service</a>
            </nav>
        </footer>
    </td>
</tr>
</table>
</body>
</html>"""


def _run(pdf, params=None):
    params = {"platformId": TEST_PLATFORM_ID, **(params or {})}
    resp = call(fa.generate_results, make_request("generate_results", body=pdf, params=params))
    return resp, (json.loads(resp.get_body()) if resp.status_code == 200 else None)


def test_input_guards(synthetic_pdf):
    assert _run(b"")[0].status_code == 400
    assert _run(b"not a pdf")[0].status_code == 400
    resp, _ = _run(synthetic_pdf)
    assert resp.status_code == 400
    assert b"JUDGES DETAILS PER SKATER" in resp.get_body()


def test_results_without_index(team_sample_pdf, storage):
    sample_pdf = team_sample_pdf
    teams, segment = extract_results(sample_pdf)
    resp, body = _run(sample_pdf, {"competition": "Test Cup", "date": "19.09.2026", "venue": "Pori"})
    assert resp.status_code == 200, resp.get_body()
    assert set(body) == {
        "id", "name", "fileName", "downloadUrl", "htmlFileName", "htmlUrl", "htmlLayout", "pages", "expiration",
    }
    # No index page and no layout choice: the classic page.
    assert body["htmlLayout"] == "classic"

    row = storage.competitions[("GLOBAL", body["id"])]
    assert row["Tool"] == "results"
    assert row["Competition"] == "Test Cup" and row["Venue"] == "Pori" and row["CompetitionDate"] == "19.09.2026"
    folder = row["FolderPath"]
    # No category and no catFile -> generic names; category badge falls back to the segment.
    assert body["htmlFileName"] == "results.htm"
    assert body["fileName"] == fa.RESULTS_PDF_FILENAME
    assert row["CatFile"] == "results.htm" and row["HtmlLayout"] == "classic"
    pdf = storage.blobs[f"{folder}/output/{fa.RESULTS_PDF_FILENAME}"]
    html = storage.blobs[f"{folder}/output/results.htm"].decode("utf-8")
    assert storage.blobs[f"{folder}/source.pdf"] == sample_pdf

    texts = page_texts(pdf)
    assert len(texts) == 1 and body["pages"] == 1
    text = texts[0]
    assert "Test Cup" in text and "Pori" in text
    for t in teams:
        assert t.name in text
    # Podium only in the native HTML page, with nation flags.
    for t in teams:
        if t.rank <= 3:
            assert t.name in html
            assert f"../flags/{t.club.upper()}.GIF" in html
        else:
            assert t.name not in html
    assert segment in html  # caption falls back to the segment line

    # Both files get generatedpapers rows (blob names, no links) and fresh links.
    assert {rk for (pk, rk) in storage.papers if pk == body["id"]} == {fa.RESULTS_PDF_FILENAME, "results.htm"}
    assert storage.papers[(body["id"], fa.RESULTS_PDF_FILENAME)]["BlobName"] == f"{folder}/output/{fa.RESULTS_PDF_FILENAME}"
    assert storage.papers[(body["id"], "results.htm")]["BlobName"] == f"{folder}/output/results.htm"
    assert not any("Url" in p for p in storage.papers.values())
    assert body["downloadUrl"].split("?")[0].endswith(f"/output/{fa.RESULTS_PDF_FILENAME}")
    assert body["htmlUrl"].split("?")[0].endswith("/output/results.htm")
    assert "sig=" in body["downloadUrl"] and "sig=" in body["htmlUrl"]


def test_tulokkaat_reuses_fsm_export_filename_and_cat_file(team_sample_pdf, storage):
    resp, body = _run(team_sample_pdf, {"category": "Tulokkaat", "catFile": "CAT003RS.htm"})
    assert resp.status_code == 200
    assert body["fileName"] == fa.TULOKKAAT_PDF_FILENAME
    assert body["htmlFileName"] == "CAT003RS.htm"
    folder = storage.competitions[("GLOBAL", body["id"])]["FolderPath"]
    assert f"{folder}/output/{fa.TULOKKAAT_PDF_FILENAME}" in storage.blobs
    assert f"{folder}/output/CAT003RS.htm" in storage.blobs


def test_pdf_filename_override_is_sanitised(team_sample_pdf, storage):
    resp, body = _run(team_sample_pdf, {"pdfFile": "../../evil/name<>.PDF"})
    assert resp.status_code == 200
    assert body["fileName"] == "name.PDF"
    resp, body = _run(team_sample_pdf, {"pdfFile": "///"})
    assert body["fileName"] == fa.RESULTS_PDF_FILENAME


def test_index_url_autofills_and_names_the_cat_page(team_sample_pdf, storage, monkeypatch):
    sample_pdf = team_sample_pdf
    seen = {}

    def fake_fetch(url, *, allowed_hosts=None, timeout=10.0):
        seen["url"], seen["hosts"] = url, allowed_hosts
        return INDEX_HTML

    monkeypatch.setattr(fa, "fetch_index_html", fake_fetch)
    teams, segment = extract_results(sample_pdf)
    url = "https://www.figureskatingresults.fi/results/2526/TEST/index.htm"
    resp, body = _run(sample_pdf, {"indexUrl": url})
    assert resp.status_code == 200, resp.get_body()
    assert seen == {"url": url, "hosts": fa.INDEX_ALLOWED_HOSTS}

    idx = index_meta.parse_index_html(INDEX_HTML)
    matched = index_meta.match_category(idx, segment)
    assert matched is not None
    assert body["htmlFileName"] == matched.cat_file
    row = storage.competitions[("GLOBAL", body["id"])]
    assert row["Competition"] == "Test Cup 2026"
    html = storage.blobs[f"{row['FolderPath']}/output/{matched.cat_file}"].decode()
    assert f"<title>Test Cup 2026 - {matched.name}</title>" in html
    # Long values wrap inside their info-bar cell, so compare whitespace-normalised text.
    pdf_text = " ".join("\n".join(page_texts(storage.blobs[f"{row['FolderPath']}/output/{body['fileName']}"])).split())
    assert "Test Cup 2026" in pdf_text and "Isomäen Jäähalli, Pori" in pdf_text and "19.09.2026" in pdf_text


def test_modern_index_page_is_parsed():
    idx = index_meta.parse_index_html(MODERN_INDEX_HTML)
    assert idx.layout == "modern"
    assert idx.competition == "Test Cup 2026 ä"
    assert idx.date == "19.09.2026 - 20.09.2026"
    # Positional: the venue has no comma here and the organizer has one.
    assert idx.venue == "Isomäen Jäähalli"
    assert [(c.name, c.cat_file, c.color) for c in idx.categories] == [
        ("Tulokkaat L1", "CAT001RS.htm", "White"),
        ("SM-Noviisit Tytöt", "CAT002RS.htm", "Red"),
        ("Noviisit L1", "CAT003RS.htm", "Blue"),
    ]
    assert idx.home_url == "https://club.example/cup?a=1&b=2"
    assert idx.contact_url == "mailto:results@club.example"
    plus = MODERN_INDEX_HTML.replace("mailto:results@club.example", "mailto:First.Last+results_1@sub-domain.club.example")
    assert index_meta.parse_index_html(plus).contact_url == "mailto:First.Last+results_1@sub-domain.club.example"
    style = idx.page_style(idx.categories[1])
    assert (style.layout, style.color, style.home_url) == ("modern", "Red", idx.home_url)
    assert idx.page_style(None).color == "White"


def test_classic_index_page_keeps_the_classic_style():
    idx = index_meta.parse_index_html(INDEX_HTML)
    assert idx.layout == "classic" and (idx.home_url, idx.contact_url) == ("", "")
    assert idx.page_style(idx.categories[0]) == PageStyle()
    # Nothing recognisable at all is still a (blank) classic page.
    assert index_meta.parse_index_html("<html></html>").layout == "classic"


@pytest.mark.parametrize("banner, contact", [
    ("javascript:alert(1)", "mailto:a@b.example?subject=x"),
    ("//club.example/x", "mailto:a b@c.example"),
    ("data:text/html,x", "mailto:a@b.example&quot;x"),
    # A query or fragment is not an address, wherever the "@" falls.
    ("ftp://club.example/x", "mailto:?bcc=other@club.example"),
    ("https://", "mailto:a@b.example#x@c.example"),
    ("http://club.example/a b", "mailto:x&amp;cc=y@club.example"),
    ("https://club.example/&quot;x", "mailto:a%3Fbcc=y@club.example"),
    ("", "mailto:a@localhost"),
])
def test_modern_index_links_that_are_not_plain_are_dropped(banner, contact):
    html = (MODERN_INDEX_HTML
            .replace("https://club.example/cup?a=1&amp;b=2", banner)
            .replace("mailto:results@club.example", contact))
    idx = index_meta.parse_index_html(html)
    assert idx.layout == "modern" and idx.categories
    assert (idx.home_url, idx.contact_url) == ("", "")


def _teams():
    return [
        TeamResult(1, "Team <A> & Co", "EVT", 3, 45.678),
        TeamResult(2, "Team B", "KoTa", 1, 40.0),
        TeamResult(3, "Team C", "ML", 2, 39.5),
        TeamResult(4, "Team D", "TTK", 4, 12.0),
    ]


def _meta(page=None):
    extra = {} if page is None else {"page": page}
    return ResultsMeta("Test Cup 2026", "19.09.2026", "Pori", "TULOKKAAT", "", category_full="Tulokkaat L1", **extra)


def test_html_page_is_classic_by_default():
    html = render_results_html(_meta(), _teams())
    assert html.startswith("<html>")
    assert '<link href="../Styles.css"' in html and '<link href="../Print.css"' in html
    assert "StylesNew.css" not in html and "fsm-" not in html
    assert '<tr class="TabHeadWhite">' in html and '<tr class="Line1White">' in html and '<tr class="Line2White">' in html
    assert '<tr class="LastLine"><td>Last Update: ' in html


def test_html_page_in_the_modern_layout():
    page = PageStyle(
        layout="modern", color="Red",
        home_url="https://club.example/cup?a=1&b=2", contact_url="mailto:results@club.example",
    )
    html = render_results_html(_meta(page), _teams())
    assert html.startswith('<!DOCTYPE html>\n<html lang="en">')
    assert "<title>Test Cup 2026 - Tulokkaat L1</title>" in html
    assert '<link href="../StylesNew.css"' in html and '<link href="../PrintNew.css"' in html
    assert '<script src="../fsm-modern.js" defer></script>' in html
    assert '"../Styles.css"' not in html and "jquery" not in html and 'Http-Equiv="refresh"' not in html
    assert ('<a href="https://club.example/cup?a=1&amp;b=2"><img class="fsm-banner" src="evt_header.jpg"') in html
    assert '<tr class="caption2"><td>Tulokkaat L1</td></tr>' in html
    assert '<tr class="TabHeadRed">' in html
    assert html.count('<tr class="Line1Red">') == 4 and html.count('<tr class="Line2Red">') == 2  # row + its flag table
    assert "White" not in html
    # Podium only, escaped, with flags — exactly as on the classic page.
    assert "Team &lt;A&gt; &amp; Co" in html and "Team D" not in html
    assert '<img src="../flags/KOTA.GIF"></td><td></td><td>KoTa</td>' in html
    assert "<td>45.68</td>" in html
    assert '<tr class="fsm-sec-footer">' in html and '<footer class="fsm-footer">' in html
    assert '<a href="https://club.example/cup?a=1&amp;b=2">Competition home page</a>' in html
    assert '<a href="mailto:results@club.example">Contact result service</a>' in html
    assert "<div>Last update: " in html and "LastLine" not in html


def test_modern_html_page_without_site_links_or_a_known_colour():
    html = render_results_html(_meta(PageStyle(layout="modern", color='x"><script>')), _teams())
    assert '<tr><td><img class="fsm-banner" src="evt_header.jpg"' in html
    assert "Competition home page" not in html and "Contact result service" not in html
    assert '<tr class="TabHeadWhite">' in html and "x&quot;" not in html and 'x"' not in html
    assert '<a href="index.htm">Event page</a>' in html


@pytest.mark.parametrize("cat_file", ["", "CAT001RS.htm", "CAT002RS.htm", "CAT003RS.htm"])
def test_modern_index_url_gives_a_modern_cat_page(team_sample_pdf, storage, monkeypatch, cat_file):
    monkeypatch.setattr(fa, "fetch_index_html", lambda url, *, allowed_hosts=None, timeout=10.0: MODERN_INDEX_HTML)
    params = {"indexUrl": "https://fs.lintuala.fi/results/season2627/TEST/"}
    if cat_file:
        params["catFile"] = cat_file
    resp, body = _run(team_sample_pdf, params)
    assert resp.status_code == 200, resp.get_body()

    idx = index_meta.parse_index_html(MODERN_INDEX_HTML)
    if cat_file:
        selected = next(c for c in idx.categories if c.cat_file == cat_file)
        assert selected.color == {"CAT001RS.htm": "White", "CAT002RS.htm": "Red", "CAT003RS.htm": "Blue"}[cat_file]
    else:
        # No page picked: the category matched from the PDF's segment line, if
        # any (it depends on the sample) — the page is modern either way.
        selected = index_meta.match_category(idx, extract_results(team_sample_pdf)[1])
    color = selected.color if selected else "White"
    assert body["htmlFileName"] == (selected.cat_file if selected else "results.htm")
    row = storage.competitions[("GLOBAL", body["id"])]
    assert row["Competition"] == "Test Cup 2026 ä" and row["Venue"] == "Isomäen Jäähalli"
    assert row["CompetitionDate"] == "19.09.2026 - 20.09.2026"
    html = storage.blobs[f"{row['FolderPath']}/output/{body['htmlFileName']}"].decode()
    if selected:
        assert f"<title>Test Cup 2026 ä - {selected.name}</title>" in html
    assert '<link href="../StylesNew.css"' in html and f'<tr class="TabHead{color}">' in html
    assert f'<tr class="Line1{color}">' in html
    assert '<a href="https://club.example/cup?a=1&amp;b=2">Competition home page</a>' in html
    assert '<a href="mailto:results@club.example">Contact result service</a>' in html


def test_classic_index_url_keeps_the_classic_cat_page(team_sample_pdf, storage, monkeypatch):
    monkeypatch.setattr(fa, "fetch_index_html", lambda url, *, allowed_hosts=None, timeout=10.0: INDEX_HTML)
    resp, body = _run(team_sample_pdf, {"indexUrl": "https://www.figureskatingresults.fi/results/2526/TEST/index.htm"})
    assert resp.status_code == 200, resp.get_body()
    assert body["htmlLayout"] == "classic"
    row = storage.competitions[("GLOBAL", body["id"])]
    html = storage.blobs[f"{row['FolderPath']}/output/{body['htmlFileName']}"].decode()
    assert '<link href="../Styles.css"' in html and "fsm-" not in html and "StylesNew" not in html


# ── layout: the operator's choice wins over what the index page says ──────────

def _html_of(storage, body):
    row = storage.competitions[("GLOBAL", body["id"])]
    assert row["HtmlLayout"] == body["htmlLayout"]
    return storage.blobs[f"{row['FolderPath']}/output/{body['htmlFileName']}"].decode()


@pytest.mark.parametrize("index_html, layout, expected", [
    (None, "", "classic"),                    # nothing fetched, nothing chosen
    (None, "classic", "classic"),
    (None, "modern", "modern"),               # new layout without an index page
    (INDEX_HTML, "", "classic"),              # follows the fetched site
    (INDEX_HTML, "modern", "modern"),         # ...unless told otherwise
    (MODERN_INDEX_HTML, "", "modern"),
    (MODERN_INDEX_HTML, "modern", "modern"),
    (MODERN_INDEX_HTML, "classic", "classic"),
    (MODERN_INDEX_HTML, " Modern ", "modern"),  # normalised
    (MODERN_INDEX_HTML, "auto", "modern"),      # not a layout: follow the index
    (INDEX_HTML, "newest", "classic"),
])
def test_layout_choice(team_sample_pdf, storage, monkeypatch, index_html, layout, expected):
    monkeypatch.setattr(fa, "fetch_index_html", lambda url, *, allowed_hosts=None, timeout=10.0: index_html)
    params = {"catFile": "CAT002RS.htm"}
    if index_html is not None:
        params["indexUrl"] = "https://fs.lintuala.fi/results/season2627/TEST/"
    if layout:
        params["layout"] = layout
    resp, body = _run(team_sample_pdf, params)
    assert resp.status_code == 200, resp.get_body()
    assert body["htmlLayout"] == expected and body["htmlFileName"] == "CAT002RS.htm"
    html = _html_of(storage, body)
    if expected == "classic":
        assert '<link href="../Styles.css"' in html and "fsm-" not in html and "StylesNew" not in html
        return
    assert '<link href="../StylesNew.css"' in html and '<footer class="fsm-footer">' in html
    if index_html is MODERN_INDEX_HTML:
        # The index knows the category's colour and the site's links.
        assert '<tr class="TabHeadRed">' in html
        assert '<a href="https://club.example/cup?a=1&amp;b=2">Competition home page</a>' in html
    else:
        # A classic index page, or none: white rows, no site links.
        assert '<tr class="TabHeadWhite">' in html
        assert "Competition home page" not in html and "Contact result service" not in html
        assert '<tr><td><img class="fsm-banner"' in html


def test_modern_layout_survives_a_failed_index_fetch(team_sample_pdf, storage, monkeypatch):
    def boom(url, *, allowed_hosts=None, timeout=10.0):
        raise index_meta.IndexFetchError("timeout")

    monkeypatch.setattr(fa, "fetch_index_html", boom)
    resp, body = _run(team_sample_pdf, {"indexUrl": "https://fs.lintuala.fi/x/", "layout": "modern", "catFile": "CAT002RS.htm"})
    assert resp.status_code == 200
    assert body["htmlLayout"] == "modern"
    assert '<link href="../StylesNew.css"' in _html_of(storage, body)


def test_resolve_page_style():
    modern = index_meta.parse_index_html(MODERN_INDEX_HTML)
    classic = index_meta.parse_index_html(INDEX_HTML)
    red = modern.categories[1]
    assert index_meta.resolve_page_style(None) == PageStyle()
    assert index_meta.resolve_page_style(None, None, "modern") == PageStyle(layout="modern")
    assert index_meta.resolve_page_style(classic, classic.categories[0]) == PageStyle()
    assert index_meta.resolve_page_style(classic, classic.categories[0], "modern") == PageStyle(layout="modern")
    assert index_meta.resolve_page_style(modern, red, "classic") == PageStyle()
    assert index_meta.resolve_page_style(modern, red) == modern.page_style(red) == PageStyle(
        layout="modern", color="Red", home_url=modern.home_url, contact_url=modern.contact_url)
    assert [index_meta.normalize_layout(v) for v in ("classic", "MODERN ", "auto", "", None, 3)] == \
        ["classic", "modern", "", "", "", ""]


def test_index_url_failure_degrades_to_operator_fields(team_sample_pdf, monkeypatch):
    def boom(url, *, allowed_hosts=None, timeout=10.0):
        raise ValueError("Host not allowed")

    monkeypatch.setattr(fa, "fetch_index_html", boom)
    resp, body = _run(team_sample_pdf, {"indexUrl": "https://evil.example/index.htm", "competition": "Manual"})
    assert resp.status_code == 200
    assert body["htmlFileName"] == "results.htm"


def test_parse_index_endpoint(monkeypatch):
    resp = call(fa.parse_index, make_request("parse_index", method="GET"))
    assert resp.status_code == 400 and b"Missing url" in resp.get_body()

    # SSRF guard: real fetch, host outside INDEX_ALLOWED_HOSTS -> 400 before any network I/O.
    resp = call(fa.parse_index, make_request("parse_index", method="GET", params={"url": "https://169.254.169.254/latest/meta-data"}))
    assert resp.status_code == 400
    assert resp.get_body().decode() == fa.INDEX_URL_REJECTED_MESSAGE
    assert b"169.254" not in resp.get_body()
    resp = call(fa.parse_index, make_request("parse_index", method="GET", params={"url": "file:///etc/passwd"}))
    assert resp.status_code == 400
    # Plain http on an allowed host with a non-default port: refused, nothing echoed.
    resp = call(fa.parse_index, make_request("parse_index", method="GET", params={"url": "http://www.figureskatingresults.fi:8080/x"}))
    assert resp.status_code == 400 and b"8080" not in resp.get_body()

    # Any fetch failure is one 502 that says nothing about the target.
    def refused(url, *, allowed_hosts=None, timeout=10.0):
        raise index_meta.IndexFetchError("redirect_host_not_allowed")

    monkeypatch.setattr(fa, "fetch_index_html", refused)
    resp = call(fa.parse_index, make_request("parse_index", method="GET", params={"url": "https://www.figureskatingresults.fi/x/index.htm"}))
    assert resp.status_code == 502 and resp.get_body() == b"Could not fetch the index page."

    monkeypatch.setattr(fa, "fetch_index_html", lambda url, *, allowed_hosts=None, timeout=10.0: INDEX_HTML)
    resp = call(fa.parse_index, make_request("parse_index", method="GET", params={"url": "https://www.figureskatingresults.fi/results/2526/X/index.htm"}))
    assert resp.status_code == 200
    body = json.loads(resp.get_body())
    assert body["competition"] == "Test Cup 2026"
    assert body["date"] == "19.09.2026"
    assert body["venue"] == "Isomäen Jäähalli, Pori"
    assert [c["catFile"] for c in body["categories"]] == ["CAT001RS.htm", "CAT002RS.htm", "CAT003RS.htm"]
    assert body["categories"][0]["name"] == "Tulokkaat L1"
    assert body["layout"] == "classic"

    # The same answer shape from a site on the modern template.
    monkeypatch.setattr(fa, "fetch_index_html", lambda url, *, allowed_hosts=None, timeout=10.0: MODERN_INDEX_HTML)
    resp = call(fa.parse_index, make_request("parse_index", method="GET", params={"url": "https://fs.lintuala.fi/results/season2627/X/"}))
    assert resp.status_code == 200
    body = json.loads(resp.get_body())
    assert set(body) == {"competition", "date", "venue", "categories", "layout"}
    assert body["layout"] == "modern"
    assert (body["competition"], body["date"], body["venue"]) == ("Test Cup 2026 ä", "19.09.2026 - 20.09.2026", "Isomäen Jäähalli")
    assert body["categories"] == [
        {"name": "Tulokkaat L1", "catFile": "CAT001RS.htm"},
        {"name": "SM-Noviisit Tytöt", "catFile": "CAT002RS.htm"},
        {"name": "Noviisit L1", "catFile": "CAT003RS.htm"},
    ]


@pytest.mark.parametrize("bad", ["", "results", "a/b\\c"])
def test_safe_pdf_filename(bad):
    out = fa._safe_pdf_filename(bad, "fallback.pdf")
    assert out.lower().endswith(".pdf") and "/" not in out and "\\" not in out


# ── catFile: the podium page's blob name ──────────────────────────────────────

@pytest.mark.parametrize("value, expected", [
    ("CAT001RS.htm", "CAT001RS.htm"),          # what the site sends (from parse_index)
    ("CAT012RS.HTML", "CAT012RS.HTML"),
    ("", "results.htm"),
    ("CAT003RS", "CAT003RS.htm"),
    ("../other-bbbbbbbb/output/x.htm", "x.htm"),
    ("..\\..\\x.htm", "x.htm"),
    ("evil.js", "evil.js.htm"),
    ("a<b>?#%.htm", "ab.htm"),
    ("..", "results.htm"),
    ("../..", "results.htm"),
    (".htm", "results.htm"),
    ("dir/", "results.htm"),
    ("x\x00\n.htm", "x.htm"),
    (None, "results.htm"),
    (["CAT001RS.htm"], "results.htm"),
    (7, "results.htm"),
])
def test_safe_html_filename(value, expected):
    assert fa._safe_html_filename(value) == expected


def test_safe_html_filename_caps_the_length():
    out = fa._safe_html_filename("A" * 500 + ".htm")
    assert len(out) == fa.MAX_OUTPUT_FILENAME and out.endswith(".htm")


@pytest.mark.parametrize("folder, name", [
    ("Cup-aaaaaaaa", ".."), ("Cup-aaaaaaaa", "../x.htm"), ("Cup-aaaaaaaa", "a\\b.htm"),
    ("Cup-aaaaaaaa", ""), ("..", "x.htm"), ("a/b", "x.htm"), ("", "x.htm"),
])
def test_output_blob_refuses_anything_outside_the_output_folder(folder, name):
    with pytest.raises(ValueError):
        fa._output_blob(folder, name)
    assert fa._output_blob("Cup-aaaaaaaa", "CAT001RS.htm") == "Cup-aaaaaaaa/output/CAT001RS.htm"


@pytest.fixture
def fake_results(monkeypatch):
    monkeypatch.setattr(fa, "extract_results", lambda pdf: ([], "TULOKKAAT"))
    monkeypatch.setattr(fa, "render_results_pdf", lambda meta, teams: b"%PDF-results")
    monkeypatch.setattr(fa, "render_results_html", lambda meta, teams: "<html></html>")


@pytest.mark.parametrize("cat_file, expected", [
    ("CAT001RS.htm", "CAT001RS.htm"),
    ("../other-bbbbbbbb/output/CAT001RS.htm", "CAT001RS.htm"),
    ("../../x", "x.htm"),
    ("..", "results.htm"),
])
def test_cat_file_stays_inside_the_records_output_folder(synthetic_pdf, storage, fake_results, cat_file, expected):
    victim = "Other-bbbbbbbb/output/CAT001RS.htm"
    storage.blobs[victim] = b"published page"
    resp, body = _run(synthetic_pdf, {"catFile": cat_file})
    assert resp.status_code == 200, resp.get_body()
    assert body["htmlFileName"] == expected
    row = storage.competitions[("GLOBAL", body["id"])]
    folder = row["FolderPath"]
    assert row["CatFile"] == expected
    assert storage.blobs[f"{folder}/output/{expected}"] == b"<html></html>"
    assert storage.papers[(body["id"], expected)]["BlobName"] == f"{folder}/output/{expected}"
    assert storage.blobs[victim] == b"published page"
    written = {name for name in storage.blobs if name != victim}
    assert all(name.startswith(f"{folder}/") and ".." not in name.split("/") for name in written)


def test_long_names_keep_the_folder_short(synthetic_pdf, storage, fake_results):
    resp, body = _run(synthetic_pdf, {"competition": "C" * 2000, "category": "K"})
    assert resp.status_code == 200, resp.get_body()
    folder = storage.competitions[("GLOBAL", body["id"])]["FolderPath"]
    assert len(folder) <= fa.MAX_FOLDER_NAME + 1 + 8 and "/" not in folder


@pytest.mark.parametrize("cat_file", ["../CAT003RS.htm", "../../x/CAT003RS.htm", "CAT003RS"])
def test_normalised_cat_file_picks_its_own_caption(synthetic_pdf, storage, fake_results, monkeypatch, cat_file):
    # The caption lookup uses the same normalised name as the stored page, so
    # the page is never saved under one category's name with another's caption.
    monkeypatch.setattr(fa, "fetch_index_html", lambda url, *, allowed_hosts=None, timeout=10.0: INDEX_HTML)
    seen = {}
    monkeypatch.setattr(fa, "render_results_html", lambda meta, teams: seen.setdefault("meta", meta) and "<html></html>")
    resp, body = _run(synthetic_pdf, {"catFile": cat_file, "indexUrl": "https://www.figureskatingresults.fi/r/index.htm"})
    assert resp.status_code == 200, resp.get_body()
    assert body["htmlFileName"] == "CAT003RS.htm"
    assert seen["meta"].category_full == "Noviisit L1"
    row = storage.competitions[("GLOBAL", body["id"])]
    assert row["CatFile"] == "CAT003RS.htm"
    assert f"{row['FolderPath']}/output/CAT003RS.htm" in storage.blobs


def test_blank_cat_file_still_auto_matches_from_the_index(synthetic_pdf, storage, fake_results, monkeypatch):
    monkeypatch.setattr(fa, "fetch_index_html", lambda url, *, allowed_hosts=None, timeout=10.0: INDEX_HTML)
    resp, body = _run(synthetic_pdf, {"indexUrl": "https://www.figureskatingresults.fi/r/index.htm"})
    assert resp.status_code == 200, resp.get_body()
    # fake_results' segment "TULOKKAAT" matches "Tulokkaat L1".
    assert body["htmlFileName"] == "CAT001RS.htm"
