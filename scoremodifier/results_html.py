"""Render the podium-only ``CAT###RS.htm`` page in the native Swiss-Timing /
FSM result-page format.

This is the second renderer over the shared
:class:`~scoremodifier.model.TeamResult` / :class:`~scoremodifier.model.ResultsMeta`
data (the PDF renderer in :mod:`scoremodifier.results` is the first). Unlike the
PDF, this file is meant to drop straight into the official results directory
beside the real ``CAT###RS.htm`` pages, so it reproduces their exact markup
(``../Styles.css`` / ``../Print.css``, the ``evt_header.jpg`` banner, the
``../flags/<ABBR>.GIF`` nation flags and the standard footer) rather than the
branded figureskatingtools styling. Per the publishing convention it lists only
the **podium** competitors (ranks 1-3) with their total points.

The only data-driven parts are the page ``<title>``, the category caption, the
"last update" stamp and the result rows; everything else is the template the
results service emits verbatim.

A results site publishes one of two page layouts, and the generated page
follows ``meta.page`` (:class:`~scoremodifier.model.PageStyle`, taken from the
competition's index page — see :mod:`scoremodifier.index_meta`):

* **classic** (the default, also without an index page): the stock FS Manager
  page — ``../Styles.css`` / ``../Print.css``, the site's jQuery scripts, the
  ``Link`` / ``LastLine`` footer rows.
* **modern**: the figureskatingtools.com template — ``../StylesNew.css`` /
  ``../PrintNew.css`` + ``../fsm-modern.js``, the theme bootstrap script, the
  ``fsm-banner`` image linked to the competition's home page, the category's
  own row colour and the ``fsm-footer`` block.
"""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape

from .model import LAYOUT_MODERN, LINE_COLORS, ResultsMeta, TeamResult, podium_teams


def _last_update() -> str:
    """A 'DD.MM.YYYY HH:MM (UTC +HH:MM)' stamp in Finnish local time, matching
    the format the live results service prints (DST-aware via zoneinfo)."""
    try:
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo("Europe/Helsinki"))
        off = now.strftime("%z")  # e.g. +0300
        off = f"{off[:3]}:{off[3:]}" if len(off) == 5 else off
        return f"{now.strftime('%d.%m.%Y %H:%M')} (UTC {off})"
    except Exception:
        return f"{datetime.now(timezone.utc).strftime('%d.%m.%Y %H:%M')} (UTC)"


def _row(t: TeamResult, idx: int, color: str = "White") -> str:
    """One result row. Rows alternate Line1<color> / Line2<color> (White on a
    classic page); the nation cell shows the ``../flags/<ABBR-UPPERCASE>.GIF``
    flag next to the abbreviation as printed in the report. FPl. and FS both
    equal the (single-segment) rank."""
    cls = f"Line1{color}" if idx % 2 == 0 else f"Line2{color}"
    abbr = t.club.strip()
    flag = abbr.upper()
    return f"""                            <tr class="{cls}">
                                <td>{t.rank}</td>
                                <td class="CellLeft"><a class="disableBiosLink">{escape(t.name)}</a></td>
                                <td><table><tr class="{cls}"><td><img src="../flags/{escape(flag)}.GIF"></td><td></td><td>{escape(abbr)}</td></tr></table></td>
                                <td>{t.segment_score:.2f}</td>
                                    <td>{t.rank}</td>
                            </tr>"""


def render_results_html(meta: ResultsMeta, teams: list[TeamResult]) -> str:
    """Return the podium-only ``CAT###RS.htm`` page in Swiss-Timing markup."""
    podium = podium_teams(teams)
    cat = meta.category_full or meta.category  # proper-case name for the caption
    category = escape(cat or meta.title or "")
    title = escape(" - ".join(p for p in (meta.competition, cat) if p) or "Result")
    year = datetime.now(timezone.utc).year
    if meta.page.layout == LAYOUT_MODERN:
        return _render_modern(meta, podium, title=title, category=category, year=year)
    rows = "\n".join(_row(t, i) for i, t in enumerate(podium))
    return f"""<html>
<head>
    <title>{title}</title>
    <meta Http-Equiv="refresh" Content="30">
    <link href="../Styles.css" rel="stylesheet" type="text/css" media="screen">
    <link href="../Print.css" rel="stylesheet" type="text/css" media="print">
    <link rel="shortcut icon" type="image/png" href="../favicon_clear.png">
    <style>
        .disableBiosLink {{
            pointer-events: none;
            cursor: default;
            color: inherit;
            text-decoration: inherit;
        }}
    </style>
</head>
<body class="PageBody">
    <script src="/results/jquery.js" type="text/javascript"></script>
    <script src="/results/default.js" type="text/javascript"></script>
    <table class="MainTab" border="0" cellpadding="0" cellspacing="0">
<tr><td><a href="https://www.isu-skating.com/"><img src="evt_header.jpg" border="0"></a></td></tr><tr class="EmptyLine14"><td>&nbsp;</td></tr>
<tr class="caption2"><td>{category}</td></tr>
<tr class="EmptyLine14"><td> &nbsp; </td></tr>
<tr class="caption3"><td>Result</td></tr>
<tr class="EmptyLine14"><td> &nbsp; </td></tr>
<tr>
    <td>
        <table width="70%" border="0" align="center" cellpadding="0" cellspacing="1" bgcolor="#606060">
            <tr>
                <td>
                    <table width="100%" align="center" border="0" cellspacing="1">
                        <tr class="TabHeadWhite">
                            <th>FPl.</th>
                            <th>Name</th>
                                                            <th>Nation</th>
                            <th>Points</th>

                                <th>FS</th>
                        </tr>

{rows}

                    </table>
                </td>
            </tr>
        </table>
    </td>
</tr><tr class="EmptyLine22"><td> &nbsp; </td></tr>
<tr class="Link"><td><a href="index.htm">Back to Event Page</a> &nbsp; &nbsp; <a href="javascript:history.go (-1)">Back</a> &nbsp; &nbsp; <a href="https://www.isu-skating.com/">Back to Home Page</a> &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; &nbsp;<a href='mailto:figureskating@st-sportservice.com'>Contact result service</a> &nbsp; &nbsp; <a href="http://www.st-sportservice.com">Created by Swiss Timing, Ltd.</a></td></tr>
<tr class="EmptyLine10"><td> &nbsp; </td></tr>
<tr class="LastLine"><td>Last Update: {_last_update()} <br /> &copy; {year} <a href="https://www.isu-skating.com/">International Skating Union</a>. All Rights Reserved.</td></tr>
</table>
</body>
</html>"""



# The theme bootstrap the modern pages carry inline (dark/light before paint).
_THEME_SCRIPT = (
    "<script>try{var fsmT=/[?&]theme=(dark|light)/.exec(location.search);"
    "if(fsmT){sessionStorage.setItem('fsmTheme',fsmT[1]);}"
    "if(sessionStorage.getItem('fsmTheme')==='dark'){document.documentElement.className+=' fsm-dark';}}"
    "catch(e){}</script>"
)
_BANNER = '<img class="fsm-banner" src="evt_header.jpg" alt="Competition banner" width="1200" height="120">'


def _render_modern(meta: ResultsMeta, podium: list[TeamResult], *, title: str, category: str, year: int) -> str:
    """The same podium page in the figureskatingtools.com template."""
    page = meta.page
    color = page.color if page.color in LINE_COLORS else "White"
    rows = "\n".join(_row(t, i, color) for i, t in enumerate(podium))
    # Both links come from the index page; one it did not carry is left out.
    home = escape(page.home_url, quote=True)
    contact = escape(page.contact_url, quote=True)
    banner = f'<a href="{home}">{_BANNER}</a>' if home else _BANNER
    nav = ['<a href="index.htm">Event page</a>', '<a href="javascript:history.go(-1)">Back</a>']
    if home:
        nav.append(f'<a href="{home}">Competition home page</a>')
    if contact:
        nav.append(f'<a href="{contact}">Contact result service</a>')
    nav_links = "\n                ".join(nav)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{title}</title>
    {_THEME_SCRIPT}
    <link href="../StylesNew.css" rel="stylesheet" type="text/css" media="screen">
    <link href="../PrintNew.css" rel="stylesheet" type="text/css" media="print">
    <link rel="shortcut icon" type="image/png" href="../favicon_clear.png">
    <style>
        .disableBiosLink {{
            pointer-events: none;
            cursor: default;
            color: inherit;
            text-decoration: inherit;
        }}
    </style>
    <script src="../fsm-modern.js" defer></script>
</head>
<body class="PageBody">
    <table class="MainTab" border="0" cellpadding="0" cellspacing="0">
<tr><td>{banner}</td></tr>
<tr class="EmptyLine14"><td>&nbsp;</td></tr>
<tr class="caption2"><td>{category}</td></tr>
<tr class="EmptyLine14"><td> &nbsp; </td></tr>
<tr class="caption3"><td>Result</td></tr>
<tr class="EmptyLine14"><td> &nbsp; </td></tr>
<tr>
    <td>
        <table width="70%" border="0" align="center" cellpadding="0" cellspacing="1" bgcolor="#606060">
            <tr>
                <td>
                    <table width="100%" align="center" border="0" cellspacing="1">
                        <tr class="TabHead{color}">
                            <th>FPl.</th>
                            <th>Name</th>
                                <th>Nation</th>
                            <th>Points</th>

                                <th>FS</th>
                        </tr>

{rows}

                    </table>
                </td>
            </tr>
        </table>
    </td>
</tr><tr class="fsm-sec-footer">
    <td>
        <footer class="fsm-footer">
            <nav>
                {nav_links}
            </nav>
            <div>Last update: {_last_update()}</div>
            <div>&copy; {year} <a href="https://www.isu-skating.com/">International Skating Union</a>. All Rights Reserved. &middot; <a href="http://www.st-sportservice.com">Created by Swiss Timing, Ltd.</a></div>
            <div>Modernized by <a href="https://figureskatingtools.com"><strong>Figureskatingtools.com</strong></a> - Supporting Figure Skating Community <span class="fsm-heart">&#10084;&#65039;</span></div>
        </footer>
    </td>
</tr>
</table>
</body>
</html>"""
