"""Score modifier tools for figure skating result PDFs."""

from .extract import extract_results
from .index_meta import (
    Category,
    IndexFetchError,
    IndexMeta,
    IndexUrlRejected,
    fetch_index_html,
    match_category,
    normalize_layout,
    parse_index_html,
    resolve_page_style,
)
from .model import PageStyle, ResultsMeta, TeamResult, podium_teams, skating_order
from .per_skater import (
    DEFAULT_FOOTER_TEXT,
    NotPerSkaterReport,
    split_per_skater,
)
from .results import render_results_pdf
from .results_html import render_results_html

__all__ = [
    "split_per_skater",
    "DEFAULT_FOOTER_TEXT",
    "NotPerSkaterReport",
    "extract_results",
    "render_results_pdf",
    "render_results_html",
    "ResultsMeta",
    "PageStyle",
    "TeamResult",
    "podium_teams",
    "skating_order",
    "IndexMeta",
    "Category",
    "parse_index_html",
    "fetch_index_html",
    "IndexFetchError",
    "IndexUrlRejected",
    "match_category",
    "normalize_layout",
    "resolve_page_style",
]
