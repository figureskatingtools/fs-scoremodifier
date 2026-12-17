"""Parse a Figure Skating Manager (Swiss Timing) competition ``index.htm``.

The page is loose, generated HTML (no semantic ids, some unquoted ``href=``),
so this parses heuristically with the standard library only — no third-party
dependency, so it lives in the core package and is shared by the CLI and the
Azure Function.

Two page layouts are in use, and a results site may publish either:

* **classic** — the stock FS Manager event page: ``caption3`` cells for the
  organizer / venue / date and one table row per segment linking the
  category's ``CAT###RS.htm``.
* **modern** — the figureskatingtools.com template (``StylesNew.css`` +
  ``fsm-modern.js``): a ``fsm-where`` line with the dates, venue and
  organizer, and one ``<section class="fsm-catgroup …" data-result=…>`` per
  category. :func:`parse_index_html` tells them apart by that markup and
  reports which one it read in :attr:`IndexMeta.layout`, so the generated
  ``CAT###RS.htm`` can match the pages it is published beside.

Pulls the competition name / date / venue and the list of category result
pages (``CAT###RS.htm``) so the caller can pick the page matching the uploaded
PDF and re-emit a podium-only version under the same filename.
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import quote, urljoin, urlsplit

from .model import LAYOUT_CLASSIC, LAYOUT_MODERN, PageStyle

_DATE_RE = re.compile(r"\b(\d{2}\.\d{2}\.\d{4})\b")
_CAT_RE = re.compile(r'href=["\']?\s*(CAT\d+RS\.htm)', re.I)
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.I | re.S)
_TD_CAPTION3_RE = re.compile(r'<td[^>]*class="caption3"[^>]*>(.*?)</td>', re.I | re.S)
_CELL_RE = re.compile(r'class="CellLeft"[^>]*>(.*?)</td>', re.I | re.S)

# Modern layout. Class values are matched as whole words inside the attribute.
_CATGROUP_TAG_RE = re.compile(r'<section\b[^>]*\bclass="[^"]*\bfsm-catgroup\b[^"]*"[^>]*>', re.I)
_WHERE_RE = re.compile(r'<div\b[^>]*\bclass="[^"]*\bfsm-where\b[^"]*"[^>]*>(.*?)</div>', re.I | re.S)
_SPAN_RE = re.compile(r"<span\b([^>]*)>(.*?)</span>", re.I | re.S)
_CATNAME_RE = re.compile(r'<h3\b[^>]*\bclass="[^"]*\bfsm-catname\b[^"]*"[^>]*>(.*?)</h3>', re.I | re.S)
_FSM_TITLE_RE = re.compile(r'<h1\b[^>]*\bclass="[^"]*\bfsm-title\b[^"]*"[^>]*>(.*?)</h1>', re.I | re.S)
_DATA_RESULT_RE = re.compile(r'\bdata-result=["\']?\s*(CAT\d+RS\.htm)', re.I)
_LINE_COLOR_RE = re.compile(r"\bLine\d(Red|Blue|Green|Yellow|White)\b")  # model.LINE_COLORS
_BANNER_LINK_RE = re.compile(
    r'<a\b[^>]*\bhref=["\']([^"\'>]+)["\'][^>]*>\s*<img\b[^>]*\bclass="[^"]*\bfsm-banner\b', re.I
)
_HOME_LINK_RE = re.compile(r'<a\b[^>]*\bhref=["\']([^"\'>]+)["\'][^>]*>\s*Competition home page\s*</a>', re.I)
_CONTACT_LINK_RE = re.compile(
    r'<a\b[^>]*\bhref=["\'](mailto:[^"\'>]+)["\'][^>]*>\s*Contact result service\s*</a>', re.I
)
# One plain address and nothing else: no "?" / "#" / "&" / "=" / "%" anywhere,
# so a query (?bcc=…, ?subject=…), a fragment or an encoded one cannot pass as
# part of the address.
_MAILTO_OK_RE = re.compile(r"mailto:[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\Z")


@dataclass
class Category:
    name: str
    cat_file: str  # e.g. "CAT003RS.htm"
    # Modern layout: the category's row colour on the site ("Red", "Blue",
    # "Green", "Yellow" or "White"); empty when the page does not say.
    color: str = ""


@dataclass
class IndexMeta:
    competition: str = ""
    date: str = ""
    venue: str = ""
    categories: list[Category] = field(default_factory=list)
    layout: str = LAYOUT_CLASSIC
    # Modern layout only: where the banner / "Competition home page" link and
    # the "Contact result service" link of every page point ("" = not found or
    # not a plain http(s) / mailto link).
    home_url: str = ""
    contact_url: str = ""

    def page_style(self, category: Category | None = None, layout: str = "") -> PageStyle:
        """The style for a ``CAT###RS.htm`` generated for ``category`` so that
        it matches this site: classic unless the index page is modern.
        ``layout`` ("classic" / "modern") overrides what the page says."""
        return resolve_page_style(self, category, layout)


def normalize_layout(value) -> str:
    """"classic" or "modern" for an operator's explicit choice, "" (= follow
    the index page) for anything else — a blank, "auto", a typo."""
    value = value.strip().lower() if isinstance(value, str) else ""
    return value if value in (LAYOUT_CLASSIC, LAYOUT_MODERN) else ""


def resolve_page_style(idx: IndexMeta | None, category: Category | None = None, layout: str = "") -> PageStyle:
    """The style of the generated ``CAT###RS.htm``.

    ``layout`` is the operator's choice: "classic" or "modern" is used as
    given, anything else follows the index page (``idx.layout``), and without
    an index page that is classic. A modern page takes what the index knows —
    the category's colour and the site's home / contact links; what it does
    not know (no index, a classic index) is White and left out.
    """
    chosen = normalize_layout(layout) or (idx.layout if idx is not None else LAYOUT_CLASSIC)
    if chosen != LAYOUT_MODERN:
        return PageStyle()
    return PageStyle(
        layout=LAYOUT_MODERN,
        color=(category.color if category else "") or "White",
        home_url=idx.home_url if idx is not None else "",
        contact_url=idx.contact_url if idx is not None else "",
    )


def _clean(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", html)).strip()


def _date_range(text: str) -> str:
    """'DD.MM.YYYY' or 'DD.MM.YYYY - DD.MM.YYYY' from the first dates in ``text``."""
    dates = _DATE_RE.findall(text)
    if not dates:
        return ""
    return dates[0] if len(dates) < 2 or dates[1] == dates[0] else f"{dates[0]} - {dates[1]}"


def _http_url(value: str) -> str:
    """``value`` when it is a plain absolute http(s) link, else ""."""
    value = unescape(value).strip()
    try:
        parts = urlsplit(value)
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return ""
    if any(c.isspace() or c in "\"'<>" or ord(c) < 0x20 for c in value):
        return ""
    return value


def _mailto_url(value: str) -> str:
    """``value`` when it is a bare ``mailto:<address>`` link, else ""."""
    value = unescape(value).strip()
    return value if _MAILTO_OK_RE.match(value) else ""


def parse_index_html(html: str) -> IndexMeta:
    """Best-effort parse of the competition index page, either layout."""
    if _CATGROUP_TAG_RE.search(html) or _WHERE_RE.search(html):
        return _parse_modern(html)
    return _parse_classic(html)


def _parse_modern(html: str) -> IndexMeta:
    """The figureskatingtools.com template (see the module docstring)."""
    meta = IndexMeta(layout=LAYOUT_MODERN)

    # The visible <h1 class="fsm-title"> is filled in by the page's script; the
    # static page carries the name in <title>.
    for rx in (_TITLE_RE, _FSM_TITLE_RE):
        m = rx.search(html)
        if m and _clean(m.group(1)):
            meta.competition = _clean(m.group(1))
            break

    # <div class="fsm-where"><span class="fsm-dates">…</span><span>venue</span>
    # <span>organizer</span></div> — positional, so a venue without a comma or
    # an organizer with one is still read right.
    where = _WHERE_RE.search(html)
    if where:
        others = []
        for attrs, inner in _SPAN_RE.findall(where.group(1)):
            text = " ".join(_clean(inner).split())
            if re.search(r"\bfsm-dates\b", attrs):
                meta.date = _date_range(text)
            else:
                others.append(text)
        if not meta.date:
            # No marked dates span: the first span that is only dates.
            for i, text in enumerate(others):
                if _DATE_RE.search(text):
                    meta.date = _date_range(text)
                    del others[i]
                    break
        if others:
            meta.venue = others[0]
    if not meta.date:
        meta.date = _date_range(html)

    m = _BANNER_LINK_RE.search(html) or _HOME_LINK_RE.search(html)
    if m:
        meta.home_url = _http_url(m.group(1))
    m = _CONTACT_LINK_RE.search(html)
    if m:
        meta.contact_url = _mailto_url(m.group(1))

    seen: set[str] = set()
    tags = list(_CATGROUP_TAG_RE.finditer(html))
    for i, tag in enumerate(tags):
        end = tags[i + 1].start() if i + 1 < len(tags) else len(html)
        chunk = html[tag.end():end]
        cm = _DATA_RESULT_RE.search(tag.group(0)) or _CAT_RE.search(chunk)
        if not cm:
            continue
        cat_file = cm.group(1)
        if cat_file in seen:
            continue
        seen.add(cat_file)
        nm = _CATNAME_RE.search(chunk)
        color = _LINE_COLOR_RE.search(tag.group(0))
        meta.categories.append(Category(
            name=" ".join(_clean(nm.group(1)).split()) if nm else "",
            cat_file=cat_file,
            color=color.group(1) if color else "",
        ))

    return meta


def _parse_classic(html: str) -> IndexMeta:
    """The stock FS Manager event page."""
    meta = IndexMeta()

    m = _TITLE_RE.search(html)
    if m:
        meta.competition = _clean(m.group(1))

    meta.date = _date_range(html)

    # caption3 cells hold the organizer ("Pori / PML") and the venue
    # ("Isomäen Jäähalli, Pori"); the venue is the one that reads like a place.
    cells = [_clean(c) for c in _TD_CAPTION3_RE.findall(html)]
    cells = [c for c in cells if c and not _DATE_RE.search(c)]
    venue = next((c for c in cells if "," in c), None)
    if venue is None:
        venue = next((c for c in cells if "/" not in c), cells[0] if cells else "")
    meta.venue = venue

    seen: set[str] = set()
    for chunk in re.split(r"(?=<tr)", html, flags=re.I):
        cm = _CAT_RE.search(chunk)
        if not cm:
            continue
        cat_file = cm.group(1)
        if cat_file in seen:
            continue
        seen.add(cat_file)
        name = next((t for t in (_clean(x) for x in _CELL_RE.findall(chunk)) if t), "")
        meta.categories.append(Category(name=name, cat_file=cat_file))

    return meta


# ── fetching (SSRF-guarded) ───────────────────────────────────────────────────

# An index page is a few tens of KiB; anything near this is not one.
MAX_INDEX_BYTES = 2 * 1024 * 1024
# Redirects followed by hand (each hop re-validated): the results service
# answers http->https and directory->index style redirects, nothing longer.
MAX_REDIRECTS = 3
# Wall-clock budget for the whole fetch, redirects and body included.
TOTAL_TIMEOUT = 20.0
USER_AGENT = "fs-scoremodifier/1.0"
_monotonic = time.monotonic  # test seam
_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_READ_CHUNK = 64 * 1024
# Characters left as they are when re-quoting a pasted path/query.
_URL_SAFE = "/%:@!$&'()*+,;=-._~"


class IndexFetchError(Exception):
    """The index page could not be fetched. ``code`` is a short machine reason
    (logged server-side; never echoed to the caller in detail)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class IndexUrlRejected(IndexFetchError, ValueError):
    """The URL itself is not acceptable (scheme, host, form) — nothing was
    requested. A ``ValueError`` so callers can answer 400."""


def _is_public_address(ip: str) -> bool:
    """True only for a globally routable unicast address (IPv4 or IPv6)."""
    try:
        addr = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        addr = mapped
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or getattr(addr, "is_site_local", False)  # fec0::/10: deprecated, yet "global" to ipaddress
        or not addr.is_global
    )


def _resolve(host: str, port: int) -> list[str]:
    """Every address ``host`` resolves to (test seam)."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


# Test seams for the real connection path.
_tcp_connect = socket.create_connection
_tls_context = ssl.create_default_context


def _open_connection(host: str, port: int, ip: str, remaining, watch):
    """An HTTPS connection to the already-validated ``ip``, with SNI and
    certificate checks against ``host`` (test seam). Connecting to the checked
    address, not the name, means a second DNS answer cannot swap it.

    ``remaining()`` is the fetch's shared budget (raises once it is spent): it
    is read again before the TCP connect and before the TLS handshake, so no
    phase gets a fresh timeout. ``watch(sock)`` hands the socket to the
    deadline watchdog before the handshake starts."""
    ctx = _tls_context()
    sock = _tcp_connect((ip, port), timeout=remaining())
    tls = None
    try:
        tls = ctx.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)
        watch(tls)
        tls.settimeout(remaining())
        tls.do_handshake()
        # Still inside the try: the budget can run out exactly here, and the
        # socket must not outlive that.
        conn = http.client.HTTPSConnection(host, port, timeout=remaining(), context=ctx)
    except BaseException:
        (tls if tls is not None else sock).close()
        raise
    conn.sock = tls
    return conn


def _host_allowed(parts, allowed: set[str] | None) -> bool:
    return allowed is None or (parts.hostname or "").lower() in allowed


def _allowed_set(allowed_hosts) -> set[str] | None:
    """Allow-list entries are host names (port 443 is the only port fetched);
    a ``host:443`` entry means the host, any other ``host:port`` never matches."""
    if allowed_hosts is None:
        return None
    out = set()
    for entry in allowed_hosts:
        entry = entry.strip().lower()
        if entry.endswith(":443"):
            entry = entry[:-4]
        if entry:
            out.add(entry)
    return out


def _check_url(url, allowed: set[str] | None, *, upgrade_http: bool):
    """Validate one hop; returns the https ``SplitResult`` to request."""
    if not isinstance(url, str) or not url.strip():
        raise IndexUrlRejected("invalid_url")
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise IndexUrlRejected("invalid_url") from None
    if not parts.hostname or parts.username is not None or parts.password is not None:
        raise IndexUrlRejected("invalid_url")
    scheme = parts.scheme.lower()
    if scheme == "http" and upgrade_http and port in (None, 80):
        # A pasted http:// link is requested over https only (the results
        # service redirects http->https anyway); plain HTTP is never sent.
        netloc = parts.netloc if port is None else parts.netloc.rsplit(":", 1)[0]
        parts = parts._replace(scheme="https", netloc=netloc)
    elif scheme != "https":
        raise IndexUrlRejected("scheme_not_allowed")
    # Port 443 only — whatever the allow-list says, in CLI mode too, and on
    # every redirect hop.
    if parts.port not in (None, 443):
        raise IndexUrlRejected("port_not_allowed")
    if not _host_allowed(parts, allowed):
        raise IndexUrlRejected("host_not_allowed")
    return parts


def fetch_index_html(url: str, *, allowed_hosts: list[str] | None = None, timeout: float = 10.0) -> str:
    """Fetch the index page as text, guarded against SSRF.

    ``allowed_hosts`` (when given) restricts the host — the Azure Function
    passes the public results host; the CLI passes ``None`` (any host). Always:
    https only (an ``http://`` link is upgraded before anything is sent), no
    credentials in the URL, port 443 only, every resolved address must be public (no private,
    loopback, link-local, multicast or reserved IPv4/IPv6), redirects are
    followed by hand at most ``MAX_REDIRECTS`` times with each hop re-checked
    the same way (https and the allow-list, no upgrade), the body is capped at
    ``MAX_INDEX_BYTES`` and the whole fetch at ``TOTAL_TIMEOUT`` seconds.

    Raises ``IndexUrlRejected`` (a ``ValueError``) for an unacceptable URL and
    ``IndexFetchError`` for anything that went wrong while fetching.
    """
    allowed = _allowed_set(allowed_hosts)
    deadline = _monotonic() + TOTAL_TIMEOUT
    parts = _check_url(url, allowed, upgrade_http=True)
    for _hop in range(MAX_REDIRECTS + 1):
        status, location, body = _get_once(parts, timeout, deadline)
        if status == 200:
            return body.decode("utf-8", "replace")
        if status in _REDIRECT_STATUSES and location:
            try:
                parts = _check_url(urljoin(parts.geturl(), location), allowed, upgrade_http=False)
            except IndexUrlRejected as e:
                # The page pointed somewhere we will not go: a fetch failure,
                # not a bad input from the caller.
                raise IndexFetchError(f"redirect_{e.code}") from None
            except ValueError:
                # urljoin refuses a malformed Location (e.g. an unclosed "[").
                raise IndexFetchError("redirect_invalid_url") from None
            continue
        raise IndexFetchError(f"upstream_status_{status}")
    raise IndexFetchError("too_many_redirects")


def _get_once(parts, timeout: float, deadline: float):
    """One GET without following redirects: (status, Location, body)."""
    host = parts.hostname
    port = parts.port or 443

    def remaining() -> float:
        left = deadline - _monotonic()
        if left <= 0:
            raise IndexFetchError("timeout")
        return min(timeout, left)

    addresses = _resolve_within(host, port, remaining())
    if not addresses:
        raise IndexFetchError("unresolvable")
    if not all(_is_public_address(ip) for ip in addresses):
        raise IndexFetchError("address_not_allowed")

    target = quote(parts.path or "/", safe=_URL_SAFE)
    if parts.query:
        target += "?" + quote(parts.query, safe=_URL_SAFE + "?")

    conn = sock = resp = None
    fired = threading.Event()
    # Hard stop at the deadline whatever the server does (slow handshake,
    # headers or body): shutting the current socket down unblocks any pending
    # read. Each connection attempt hands its socket over before the handshake.
    current: dict = {}

    def watch(s) -> None:
        current["sock"] = s

    watchdog = threading.Timer(max(deadline - _monotonic(), 0.0), _abort_socket, (current, fired))
    watchdog.daemon = True
    watchdog.start()
    try:
        # Every address was checked above; try them in order (e.g. an
        # unreachable IPv6 answer before a working IPv4 one), never resolving
        # the name again, all within the same budget.
        last_error = None
        for ip in addresses:
            try:
                conn = _open_connection(host, port, ip, remaining, watch)
                break
            except IndexFetchError:
                raise
            except Exception as e:  # refused, unreachable, TLS failure
                if fired.is_set() or _monotonic() >= deadline:
                    raise IndexFetchError("timeout") from None
                last_error = e
        if conn is None:
            raise IndexFetchError(f"unreachable_{type(last_error).__name__}")
        # Kept here: http.client drops conn.sock for a closing response, but
        # the response still reads from this socket.
        sock = getattr(conn, "sock", None)
        if sock is not None:
            current["sock"] = sock
        remaining()
        conn.request("GET", target, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"})
        resp = conn.getresponse()
        status = resp.status
        if status in _REDIRECT_STATUSES:
            return status, resp.getheader("Location"), b""
        if status != 200:
            return status, None, b""
        expected = _declared_length(resp)
        if expected is not None and expected > MAX_INDEX_BYTES:
            raise IndexFetchError("too_large")
        # read1: at most one read from the socket per call, so the deadline is
        # checked between reads even when the server trickles bytes.
        read = getattr(resp, "read1", None) or resp.read
        chunks, total = [], 0
        while True:
            left = remaining()
            if expected is not None and total == expected:
                # The declared length is in: nothing more to wait for. For a
                # closing response http.client has closed the socket by now.
                break
            if sock is not None:
                try:
                    sock.settimeout(left)
                except OSError:
                    # Already closed by http.client (a finished closing
                    # response): the read below returns EOF at once.
                    pass
            chunk = read(min(_READ_CHUNK, MAX_INDEX_BYTES + 1 - total))
            if not chunk:
                # EOF: a cut-off response is not an index page.
                if expected is not None and total != expected:
                    raise IndexFetchError("incomplete_body")
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > MAX_INDEX_BYTES:
                raise IndexFetchError("too_large")
        remaining()
        return status, None, b"".join(chunks)
    except IndexFetchError:
        raise
    except Exception as e:  # socket, TLS, HTTP protocol errors
        if fired.is_set() or _monotonic() >= deadline:
            raise IndexFetchError("timeout") from None
        raise IndexFetchError(f"unreachable_{type(e).__name__}") from None
    finally:
        if watchdog is not None:
            watchdog.cancel()
        # A closing response owns the socket (http.client hands it over), and
        # conn.close() does not reach it: close it here, read to the end or
        # not (a redirect, an error status, an oversize or cut-off body).
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
        if conn is not None:
            conn.close()


def _declared_length(resp) -> int | None:
    """The body length the response declares; None when it declares none or is
    chunked. A malformed value, or repeated headers that disagree, is refused
    (RFC 9110 section 8.6): http.client would quietly pick one or read to EOF,
    and the completeness check would have nothing to hold the body to."""
    if getattr(resp, "chunked", False):
        return None
    headers = getattr(resp, "headers", None)
    raw = headers.get_all("Content-Length") if headers is not None else None
    if raw is None:
        one = resp.getheader("Content-Length")
        raw = [] if one is None else [one]
    values = {part.strip() for value in raw for part in str(value).split(",")}
    if not values:
        return None
    if len(values) != 1:
        raise IndexFetchError("bad_content_length")
    (value,) = values
    if not (value.isascii() and value.isdigit()):
        raise IndexFetchError("bad_content_length")
    return int(value)


def _abort_socket(current: dict, fired: threading.Event) -> None:
    fired.set()
    sock = current.get("sock")
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except Exception:
        pass


# An abandoned lookup keeps its thread until getaddrinfo returns. At most this
# many lookups may be in flight (running or abandoned): behind a stalled
# resolver further fetches fail at once instead of piling up threads.
MAX_DNS_LOOKUPS = 8
_dns_slots = threading.BoundedSemaphore(MAX_DNS_LOOKUPS)


def _resolve_within(host: str, port: int, timeout: float) -> list[str]:
    """``_resolve`` bounded by ``timeout``: getaddrinfo cannot be interrupted,
    so it runs in a daemon thread and is abandoned when it is too slow. Each
    call has its own result holder, so an abandoned lookup can never answer a
    later one, and each holds one of ``MAX_DNS_LOOKUPS`` slots until it
    really ends."""
    slots = _dns_slots
    if not slots.acquire(blocking=False):
        raise IndexFetchError("dns_busy")
    box: dict = {}
    done = threading.Event()

    def work():
        try:
            box["addresses"] = list(_resolve(host, port))
        except BaseException as e:  # reported to the waiting caller
            box["error"] = e
        finally:
            slots.release()
            done.set()

    try:
        threading.Thread(target=work, name="index-dns", daemon=True).start()
    except RuntimeError:  # no thread to be had
        slots.release()
        raise IndexFetchError("dns_busy") from None
    if not done.wait(timeout):
        raise IndexFetchError("timeout")
    if "error" in box:
        if isinstance(box["error"], (OSError, UnicodeError)):
            raise IndexFetchError("unresolvable")
        raise IndexFetchError(f"unresolvable_{type(box['error']).__name__}")
    return box["addresses"]


def match_category(meta: IndexMeta, segment: str) -> Category | None:
    """Pick the category whose name best matches the PDF segment line.

    Scores by shared word tokens (case-insensitive); returns ``None`` if there
    is no overlap so the caller can fall back to asking the operator.
    """
    if not meta.categories:
        return None
    seg_tokens = set(re.findall(r"\w+", segment.lower()))
    best, best_score = None, 0
    for cat in meta.categories:
        score = len(seg_tokens & set(re.findall(r"\w+", cat.name.lower())))
        if score > best_score:
            best, best_score = cat, score
    return best
