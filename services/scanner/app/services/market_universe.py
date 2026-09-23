"""Authoritative NSE watchlist sources and deterministic universe selection.

This module has no database dependency.  A caller downloads one immutable
snapshot, reviews its hashes/audit, and only then writes memberships.
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from html import unescape
from typing import Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

import httpx

NIFTY_ROOT = "https://www.niftyindices.com"
MAIN_BOARD_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
MII_URL = "https://nsearchives.nseindia.com/content/cm/NSE_CM_security_{date:%d%m%Y}.csv.gz"
BHAVCOPY_URL = (
    "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{date:%Y%m%d}_F_0000.csv.zip"
)
MIN_PRICE = Decimal("10")
NSE_2000_SIZE = 2000
Priority = Literal["total_market", "recent_listing", "liquidity"]


class UniverseSourceError(ValueError):
    """An official source is missing, malformed, stale, or inconsistent."""


class EquityInstrument(Protocol):
    instrument_key: str
    symbol: str
    segment: str
    instrument_type: str
    isin: str | None
    active: bool


@dataclass(frozen=True, slots=True)
class PresetDefinition:
    slug: str
    name: str
    group: Literal["broad", "sectoral"]
    page_url: str
    provenance: str = "NSE Indices"
    price_filtered: bool = False


def _preset(slug: str, name: str, group: Literal["broad", "sectoral"], path: str):
    return PresetDefinition(slug, name, group, f"{NIFTY_ROOT}{path}")


BROAD_PRESETS = (
    _preset("nifty50", "Nifty 50", "broad", "/indices/equity/broad-based-indices/nifty--50"),
    _preset(
        "nifty-next-50",
        "Nifty Next 50",
        "broad",
        "/indices/equity/broad-based-indices/nifty-next-50",
    ),
    _preset("nifty100", "Nifty 100", "broad", "/indices/equity/broad-based-indices/nifty-100"),
    _preset(
        "nifty-next-100",
        "Nifty Next 100",
        "broad",
        "/indices/equity/broad-based-indices/nifty-next-100",
    ),
    _preset("nifty200", "Nifty 200", "broad", "/indices/equity/broad-based-indices/nifty-200"),
    _preset(
        "nifty-total-market",
        "Nifty Total Market",
        "broad",
        "/indices/equity/broad-based-indices/nifty-total-market",
    ),
    _preset("nifty500", "Nifty 500", "broad", "/indices/equity/broad-based-indices/nifty-500"),
    _preset(
        "nifty500-multicap-50-25-25",
        "Nifty500 Multicap 50:25:25",
        "broad",
        "/indices/equity/broad-based-indices/nifty500-multicap-50-25-25-index",
    ),
    _preset(
        "nifty500-large-mid-small-equal-cap",
        "Nifty500 LargeMidSmall Equal-Cap Weighted",
        "broad",
        "/indices/equity/broad-based-indices/nifty500-large-midsmall-equal-cap-weighted",
    ),
    _preset(
        "nifty-midcap-150",
        "Nifty Midcap150",
        "broad",
        "/indices/equity/broad-based-indices/nifty-midcap-150",
    ),
    _preset(
        "nifty-midcap-50",
        "Nifty Midcap 50",
        "broad",
        "/indices/equity/broad-based-indices/nifty-midcap-50",
    ),
    _preset(
        "nifty-midcap-select",
        "Nifty Midcap Select",
        "broad",
        "/indices/equity/broad-based-indices/nifty-midcap-select-index",
    ),
    _preset(
        "nifty-midcap-100",
        "Nifty Midcap 100",
        "broad",
        "/indices/equity/broad-based-indices/nifty-midcap-100",
    ),
    _preset(
        "nifty-smallcap-500",
        "Nifty Smallcap 500",
        "broad",
        "/indices/equity/broad-based-indices/nifty-smallcap-500",
    ),
    _preset(
        "nifty-smallcap-250",
        "Nifty Smallcap 250",
        "broad",
        "/indices/equity/broad-based-indices/niftysmallcap250",
    ),
    _preset(
        "nifty-smallcap-50",
        "Nifty Smallcap 50",
        "broad",
        "/indices/equity/broad-based-indices/niftysmallcap50",
    ),
    _preset(
        "nifty-smallcap-100",
        "Nifty Smallcap 100",
        "broad",
        "/indices/equity/broad-based-indices/nifty-smallcap-100",
    ),
    _preset(
        "nifty-microcap-250",
        "Nifty Microcap 250",
        "broad",
        "/indices/equity/broad-based-indices/nifty-microcap-250",
    ),
    _preset(
        "nifty-large-midcap-250",
        "Nifty LargeMidcap 250",
        "broad",
        "/indices/equity/broad-based-indices/nifty-largemidcap-250",
    ),
    _preset(
        "nifty-mid-smallcap-400",
        "Nifty MidSmallcap 400",
        "broad",
        "/indices/equity/broad-based-indices/nifty-midsmallcap-400",
    ),
    _preset(
        "nifty-mid-smallcap-400-50-50",
        "Nifty MidSmallcap400 50:50",
        "broad",
        "/indices/equity/broad-based-indices/nifty-midsmallcap400-50-50",
    ),
    _preset(
        "nifty-india-fpi-150",
        "Nifty India FPI 150",
        "broad",
        "/indices/equity/broad-based-indices/nifty-india-fpi-150",
    ),
)

_SECTOR_PAGES = (
    ("nifty-auto", "Nifty Auto", "nifty-auto"),
    ("nifty-bank", "Nifty Bank", "nifty-bank"),
    ("nifty-capital-goods", "Nifty Capital Goods", "nifty-capital-goods"),
    ("nifty-cement", "Nifty Cement", "nifty-cement"),
    ("nifty-chemicals", "Nifty Chemicals", "nifty-chemicals"),
    (
        "nifty-commercial-transport-services",
        "Nifty Commercial & Transport Services",
        "nifty-commercial---transport-services",
    ),
    ("nifty-construction", "Nifty Construction", "nifty-construction"),
    ("nifty-consumer-durables", "Nifty Consumer Durables", "nifty-consumer-durables-index"),
    ("nifty-consumer-services", "Nifty Consumer Services", "nifty-consumer-services"),
    ("nifty-financial-services", "Nifty Financial Services", "nifty-financial-services"),
    (
        "nifty-financial-services-25-50",
        "Nifty Financial Services 25/50",
        "nifty-financial-services-25-50-index",
    ),
    (
        "nifty-financial-services-ex-bank",
        "Nifty Financial Services Ex Bank",
        "nifty-financial--services-ex-bank",
    ),
    ("nifty-fmcg", "Nifty FMCG", "nifty-fmcg"),
    ("nifty-healthcare", "Nifty Healthcare", "nifty-healthcare-index"),
    ("nifty-hospitals", "Nifty Hospitals", "nifty-hospitals"),
    ("nifty-housing-finance", "Nifty Housing Finance", "nifty-housing-finance"),
    ("nifty-insurance", "Nifty Insurance", "nifty-insurance"),
    ("nifty-it", "Nifty IT", "nifty-it"),
    ("nifty-media", "Nifty Media", "nifty-media"),
    ("nifty-metal", "Nifty Metal", "nifty-metal"),
    ("nifty-nbfc", "Nifty NBFC", "nifty-nbfc"),
    ("nifty-oil-gas", "Nifty Oil and Gas", "nifty-oil-and-gas-index"),
    ("nifty-pharma", "Nifty Pharma", "nifty-pharma"),
    ("nifty-power", "Nifty Power", "nifty-power"),
    ("nifty-private-bank", "Nifty Private Bank", "nifty-private-bank"),
    ("nifty-psu-bank", "Nifty PSU Bank", "nifty-psu-bank"),
    ("nifty-realty", "Nifty Realty", "nifty-realty"),
    ("nifty-retail", "Nifty Retail", "nifty-retail"),
    ("nifty-telecommunications", "Nifty Telecommunications", "nifty-telecommunications"),
    ("nifty500-healthcare", "Nifty500 Healthcare", "nifty500-healthcare"),
    (
        "nifty-mid-small-financial-services",
        "Nifty MidSmall Financial Services",
        "nifty-midsmall--financial-services",
    ),
    ("nifty-mid-small-healthcare", "Nifty MidSmall Healthcare", "nifty-midsmallhealthcare"),
    (
        "nifty-mid-small-it-telecom",
        "Nifty MidSmall IT & Telecom",
        "nifty-midsmall--it-telecom",
    ),
)
SECTORAL_PRESETS = tuple(
    _preset(slug, name, "sectoral", f"/indices/equity/sectoral-indices/{page}")
    for slug, name, page in _SECTOR_PAGES
)
INDEX_PRESETS = (*BROAD_PRESETS, *SECTORAL_PRESETS)
PRESETS_BY_SLUG = {preset.slug: preset for preset in INDEX_PRESETS}


@dataclass(frozen=True, slots=True)
class SourceArtifact:
    name: str
    url: str
    source_date: date | None
    downloaded_at: datetime
    sha256: str
    content: bytes

    @classmethod
    def create(cls, name: str, url: str, content: bytes, source_date: date | None = None):
        if not content:
            raise UniverseSourceError(f"{name} returned an empty file")
        return cls(
            name, url, source_date, datetime.now(UTC), hashlib.sha256(content).hexdigest(), content
        )


@dataclass(frozen=True, slots=True)
class ListedSecurity:
    symbol: str
    name: str
    series: str
    isin: str
    listing_date: date


@dataclass(frozen=True, slots=True)
class MiiSecurity:
    symbol: str
    series: str
    isin: str
    normal_market_eligible: bool


@dataclass(frozen=True, slots=True)
class Trade:
    session: date
    symbol: str
    series: str
    close: Decimal
    volume: Decimal
    traded_value: Decimal


@dataclass(frozen=True, slots=True)
class IndexMember:
    symbol: str
    company: str
    industry: str
    isin: str | None = None


@dataclass(frozen=True, slots=True)
class UniverseMember:
    symbol: str
    isin: str
    instrument_key: str
    close: Decimal
    average_traded_value: Decimal
    listing_date: date
    priority: Priority
    rank: int


@dataclass(frozen=True, slots=True)
class Rejection:
    symbol: str
    isin: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class UniverseSelection:
    members: tuple[UniverseMember, ...]
    rejected: tuple[Rejection, ...]


@dataclass(frozen=True, slots=True)
class UniverseAudit:
    generated_at: datetime
    policy: Mapping[str, object]
    source_metadata: tuple[Mapping[str, object], ...]
    retained: tuple[str, ...]
    added: tuple[str, ...]
    removed: tuple[str, ...]
    removal_reasons: Mapping[str, str]
    rejected: tuple[Rejection, ...]
    members: tuple[UniverseMember, ...]

    def json_bytes(self) -> bytes:
        def encode(value):
            if isinstance(value, (date, datetime, Decimal)):
                return str(value)
            raise TypeError

        return json.dumps(asdict(self), default=encode, indent=2, sort_keys=True).encode()

    def csv_bytes(self) -> bytes:
        """Return a reviewable row per selected, removed, or rejected security."""
        output = io.StringIO(newline="")
        fields = (
            "status",
            "symbol",
            "isin",
            "instrument_key",
            "close",
            "average_traded_value",
            "listing_date",
            "priority",
            "rank",
            "reason",
        )
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        retained = set(self.retained)
        for member in self.members:
            writer.writerow(
                {
                    "status": "retained" if member.isin in retained else "added",
                    "symbol": member.symbol,
                    "isin": member.isin,
                    "instrument_key": member.instrument_key,
                    "close": member.close,
                    "average_traded_value": member.average_traded_value,
                    "listing_date": member.listing_date,
                    "priority": member.priority,
                    "rank": member.rank,
                }
            )
        for isin in self.removed:
            writer.writerow(
                {
                    "status": "removed",
                    "isin": isin,
                    "reason": self.removal_reasons[isin],
                }
            )
        for item in self.rejected:
            writer.writerow(
                {
                    "status": "rejected",
                    "symbol": item.symbol,
                    "isin": item.isin or "",
                    "reason": item.reason,
                }
            )
        return output.getvalue().encode("utf-8")


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    """Parsed data plus the exact source bytes and hashes used to build it."""

    main_board: tuple[ListedSecurity, ...]
    mii: tuple[MiiSecurity, ...]
    bhavcopies: tuple[tuple[Trade, ...], ...]
    artifacts: tuple[SourceArtifact, ...]


def _csv_rows(content: bytes, source: str) -> list[dict[str, str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or None in rows[0]:
        raise UniverseSourceError(f"{source} is empty or malformed")
    return [{str(k).strip(): (v or "").strip() for k, v in row.items()} for row in rows]


def _required(row: Mapping[str, str], *names: str) -> str:
    for name in names:
        if value := row.get(name, "").strip():
            return value
    raise UniverseSourceError(f"required CSV column/value missing: {' / '.join(names)}")


def _decimal(row: Mapping[str, str], *names: str) -> Decimal:
    try:
        return Decimal(_required(row, *names).replace(",", ""))
    except InvalidOperation as exc:
        raise UniverseSourceError(f"invalid number in {' / '.join(names)}") from exc


def parse_main_board(content: bytes) -> tuple[ListedSecurity, ...]:
    securities = []
    for row in _csv_rows(content, "NSE main-board list"):
        try:
            listed = datetime.strptime(_required(row, "DATE OF LISTING"), "%d-%b-%Y").date()
        except ValueError as exc:
            raise UniverseSourceError("invalid main-board listing date") from exc
        securities.append(
            ListedSecurity(
                _required(row, "SYMBOL").upper(),
                _required(row, "NAME OF COMPANY"),
                _required(row, "SERIES").upper(),
                _required(row, "ISIN NUMBER").upper(),
                listed,
            )
        )
    return tuple(securities)


def parse_mii_security(content: bytes) -> tuple[MiiSecurity, ...]:
    try:
        content = gzip.decompress(content)
    except (gzip.BadGzipFile, EOFError) as exc:
        raise UniverseSourceError("MII security file is not valid gzip") from exc
    return tuple(
        MiiSecurity(
            _required(row, "TckrSymb").upper(),
            _required(row, "SctySrs").upper(),
            _required(row, "ISIN").upper(),
            row.get("ElgbltyNrmlMkt") == "1" and row.get("DelFlg", "N").upper() != "Y",
        )
        for row in _csv_rows(content, "NSE MII security file")
    )


def parse_bhavcopy(content: bytes, expected_session: date | None = None) -> tuple[Trade, ...]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            files = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(files) != 1:
                raise UniverseSourceError("bhavcopy must contain exactly one CSV")
            rows = _csv_rows(archive.read(files[0]), "NSE UDiFF bhavcopy")
    except zipfile.BadZipFile as exc:
        raise UniverseSourceError("bhavcopy is not a valid zip") from exc
    trades = []
    for row in rows:
        raw_date = _required(row, "TradDt", "BizDt", "TRADE_DATE")[:10]
        try:
            session = date.fromisoformat(raw_date)
        except ValueError:
            try:
                session = datetime.strptime(raw_date, "%d-%b-%Y").date()
            except ValueError as exc:
                raise UniverseSourceError("invalid bhavcopy session date") from exc
        if expected_session is not None and session != expected_session:
            raise UniverseSourceError("bhavcopy date does not match its requested session")
        volume = _decimal(row, "TtlTradgVol", "TOTTRDQTY", "TTL_TRD_QNTY")
        close = _decimal(row, "ClsPric", "CLOSE", "CLOSE_PRICE")
        value_text = next(
            (
                row.get(name, "")
                for name in ("TtlTrfVal", "TOTTRDVAL", "TURNOVER_LACS")
                if row.get(name, "")
            ),
            "",
        )
        traded_value = Decimal(value_text.replace(",", "")) if value_text else close * volume
        trades.append(
            Trade(
                session,
                _required(row, "TckrSymb", "SYMBOL").upper(),
                _required(row, "SctySrs", "SERIES").upper(),
                close,
                volume,
                traded_value,
            )
        )
    return tuple(trades)


def parse_index_constituents(content: bytes) -> tuple[IndexMember, ...]:
    result = []
    for row in _csv_rows(content, "NSE Indices constituent file"):
        symbol = _required(row, "Symbol", "SYMBOL").upper()
        # Corporate-action balancing rows such as DUMMYHEG are index
        # calculation placeholders rather than tradable securities.
        if symbol.startswith("DUMMY"):
            continue
        result.append(
            IndexMember(
                symbol,
                row.get("Company Name", row.get("Company", "")).strip(),
                row.get("Industry", "").strip(),
                (row.get("ISIN Code") or row.get("ISIN") or "").strip().upper() or None,
            )
        )
    if not result:
        raise UniverseSourceError("index constituent file contains no tradable securities")
    if len({member.symbol for member in result}) != len(result):
        raise UniverseSourceError("index constituent file contains duplicate symbols")
    return tuple(result)


_CONSTITUENT_RE = re.compile(r'href=["\']([^"\']*/IndexConstituent/[^"\']+\.csv)["\']', re.I)


def constituent_url(page: bytes, page_url: str) -> str:
    text = page.decode("utf-8", errors="replace")
    match = _CONSTITUENT_RE.search(text)
    if not match:
        raise UniverseSourceError(f"index page has no constituent download: {page_url}")
    url = unescape(match.group(1))
    if url.startswith("/"):
        url = f"{NIFTY_ROOT}{url}"
    parts = urlsplit(url)
    path = re.sub(r"/+", "/", parts.path)
    url = urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    if (
        parts.scheme != "https"
        or parts.netloc.lower() != "www.niftyindices.com"
        or not path.startswith("/IndexConstituent/")
        or not path.lower().endswith(".csv")
    ):
        raise UniverseSourceError(f"index page returned an unexpected constituent URL: {url}")
    return url


Fetch = Callable[[str], Awaitable[bytes]]


async def _fetch(url: str) -> bytes:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; PurpleScanner/1.0)", "Referer": NIFTY_ROOT}
    async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=30) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.content


async def download_index(
    preset: PresetDefinition, fetch: Fetch = _fetch
) -> tuple[SourceArtifact, SourceArtifact, tuple[IndexMember, ...]]:
    try:
        page_content = await fetch(preset.page_url)
        page = SourceArtifact.create(f"{preset.slug}:page", preset.page_url, page_content)
        url = constituent_url(page_content, preset.page_url)
        csv_content = await fetch(url)
        constituents = parse_index_constituents(csv_content)
    except (httpx.HTTPError, UniverseSourceError) as exc:
        raise UniverseSourceError(f"could not load {preset.name}: {exc}") from exc
    return page, SourceArtifact.create(preset.slug, url, csv_content), constituents


async def download_market_snapshot(
    sessions: Sequence[date], fetch: Fetch = _fetch
) -> MarketSnapshot:
    """Download main-board, latest MII, and exactly 20 known completed sessions."""
    ordered = tuple(sorted(set(sessions)))
    if len(ordered) != 20:
        raise UniverseSourceError("exactly 20 distinct completed sessions are required")
    urls = (
        MAIN_BOARD_URL,
        MII_URL.format(date=ordered[-1]),
        *(BHAVCOPY_URL.format(date=day) for day in ordered),
    )
    try:
        payloads = await asyncio.gather(*(fetch(url) for url in urls))
        artifacts = (
            SourceArtifact.create("nse-main-board", urls[0], payloads[0]),
            SourceArtifact.create("nse-mii-security", urls[1], payloads[1], ordered[-1]),
            *(
                SourceArtifact.create(f"nse-bhavcopy-{day}", url, body, day)
                for day, url, body in zip(ordered, urls[2:], payloads[2:], strict=True)
            ),
        )
        main_board = parse_main_board(payloads[0])
        mii = parse_mii_security(payloads[1])
        bhavcopies = tuple(
            parse_bhavcopy(body, day) for day, body in zip(ordered, payloads[2:], strict=True)
        )
    except (httpx.HTTPError, UniverseSourceError) as exc:
        raise UniverseSourceError(f"could not build NSE market snapshot: {exc}") from exc
    return MarketSnapshot(main_board, mii, bhavcopies, artifacts)


def derived_industries(
    total_market: Sequence[IndexMember], eligible_isins: Iterable[str]
) -> dict[str, tuple[IndexMember, ...]]:
    eligible = {isin.upper() for isin in eligible_isins}
    groups: dict[str, list[IndexMember]] = defaultdict(list)
    for member in total_market:
        if member.industry and member.isin and member.isin in eligible:
            groups[member.industry].append(member)
    return {
        industry: tuple(sorted(members, key=lambda item: item.symbol))
        for industry, members in sorted(groups.items())
    }


def select_nse2000(
    main_board: Sequence[ListedSecurity],
    mii: Sequence[MiiSecurity],
    bhavcopies: Sequence[Sequence[Trade]],
    instruments: Sequence[EquityInstrument],
    *,
    total_market_isins: Iterable[str],
    important_isins: Iterable[str] = (),
    as_of: date,
    target: int = NSE_2000_SIZE,
) -> UniverseSelection:
    if len(bhavcopies) != 20:
        raise UniverseSourceError("exactly 20 completed-session bhavcopies are required")
    copy_sessions = [{trade.session for trade in copy} for copy in bhavcopies]
    if any(len(values) != 1 for values in copy_sessions):
        raise UniverseSourceError("each bhavcopy must contain one session")
    ordered_copies = sorted(
        (
            (next(iter(values)), copy)
            for values, copy in zip(copy_sessions, bhavcopies, strict=True)
        ),
        key=lambda item: item[0],
    )
    sessions = [item[0] for item in ordered_copies]
    if len(set(sessions)) != 20 or sessions[-1] > as_of:
        raise UniverseSourceError("bhavcopies must cover 20 distinct completed sessions")
    listed_by_isin = {
        item.isin: item
        for item in main_board
        if item.series == "EQ" and item.isin.startswith("INE")
    }
    active = {
        (item.isin, item.symbol)
        for item in mii
        if item.series == "EQ" and item.normal_market_eligible
    }
    upstox: dict[str, list[EquityInstrument]] = defaultdict(list)
    for item in instruments:
        if (
            item.active
            and item.segment.upper() == "NSE_EQ"
            and item.instrument_type.upper() == "EQ"
            and item.isin
        ):
            upstox[item.isin.upper()].append(item)
    trade_maps: list[dict[tuple[str, str], Trade]] = []
    for _, session_trades in ordered_copies:
        mapping = {(trade.symbol, trade.series): trade for trade in session_trades}
        if len(mapping) != len(session_trades):
            raise UniverseSourceError("bhavcopy contains duplicate symbol/series rows")
        trade_maps.append(mapping)
    latest = trade_maps[-1]
    total_market = {value.upper() for value in total_market_isins}
    important = {value.upper() for value in important_isins}
    recent_cutoff = as_of - timedelta(days=365)
    rejected: list[Rejection] = []
    candidates: list[tuple[ListedSecurity, EquityInstrument, Trade, Decimal, Priority]] = []
    for isin, security in listed_by_isin.items():
        if (isin, security.symbol) not in active:
            rejected.append(
                Rejection(security.symbol, isin, "inactive_or_not_normal_market_eligible")
            )
            continue
        matches = upstox.get(isin, [])
        if len(matches) != 1:
            rejected.append(Rejection(security.symbol, isin, "missing_or_ambiguous_upstox_isin"))
            continue
        last = latest.get((security.symbol, "EQ"))
        if last is None or last.volume <= 0:
            rejected.append(Rejection(security.symbol, isin, "not_traded_latest_session"))
            continue
        if last.close < MIN_PRICE:
            rejected.append(Rejection(security.symbol, isin, "close_below_10"))
            continue
        first_session = max(security.listing_date, sessions[0])
        denominator = sum(day >= first_session for day in sessions)
        if denominator <= 0:
            rejected.append(Rejection(security.symbol, isin, "listing_after_latest_session"))
            continue
        turnover = Decimal(0)
        for day, copy in zip(sessions, trade_maps, strict=True):
            trade = copy.get((security.symbol, "EQ"))
            if day >= first_session and trade is not None:
                turnover += trade.traded_value
        priority: Priority
        if isin in total_market:
            priority = "total_market"
        elif security.listing_date >= recent_cutoff:
            priority = "recent_listing"
        else:
            priority = "liquidity"
        candidates.append((security, matches[0], last, turnover / denominator, priority))
    priority_order = {"total_market": 0, "recent_listing": 1, "liquidity": 2}
    candidates.sort(
        key=lambda item: (priority_order[item[4]], -item[3], item[0].symbol, item[0].isin)
    )
    protected = [item for item in candidates if item[4] != "liquidity"]
    if len(protected) > target:
        raise UniverseSourceError(
            f"priority groups contain {len(protected)} stocks, above target {target}"
        )
    if len(candidates) < target:
        raise UniverseSourceError(
            f"only {len(candidates)} eligible NSE stocks exist; {target} required"
        )
    selected = candidates[:target]
    selected_isins = {item[0].isin for item in selected}
    eligible_important = {item[0].isin for item in candidates} & important
    missing_important = sorted(eligible_important - selected_isins)
    if missing_important:
        omitted = ", ".join(missing_important[:10])
        raise UniverseSourceError(f"eligible important-index constituents were omitted: {omitted}")
    members = tuple(
        UniverseMember(
            item[0].symbol,
            item[0].isin,
            item[1].instrument_key,
            item[2].close,
            item[3],
            item[0].listing_date,
            item[4],
            rank,
        )
        for rank, item in enumerate(selected, 1)
    )
    return UniverseSelection(members, tuple(rejected))


def build_audit(
    selection: UniverseSelection,
    artifacts: Sequence[SourceArtifact],
    previous_instruments: Iterable[EquityInstrument] = (),
) -> UniverseAudit:
    current = {member.isin for member in selection.members}
    previous_rows = tuple(previous_instruments)
    previous = {row.isin.upper() for row in previous_rows if row.isin}
    removed = tuple(sorted(previous - current))
    rejected_reasons = {
        item.isin: item.reason for item in selection.rejected if item.isin is not None
    }
    previous_by_isin = {row.isin.upper(): row for row in previous_rows if row.isin}

    def removal_reason(isin: str) -> str:
        if reason := rejected_reasons.get(isin):
            return reason
        row = previous_by_isin[isin]
        kind = row.instrument_type.upper()
        if not row.active:
            return "inactive_provider_instrument"
        if not isin.startswith("INE"):
            return "fund_etf_or_non_company_security"
        if kind in {"SM", "ST"}:
            return "sme_series"
        if kind in {"BE", "BZ"}:
            return "trade_for_trade_series"
        if kind != "EQ":
            return "unsupported_equity_series"
        return "not_selected_after_liquidity_ranking"

    removal_reasons = {isin: removal_reason(isin) for isin in removed}
    metadata = tuple(
        {
            "name": item.name,
            "url": item.url,
            "sourceDate": item.source_date,
            "downloadedAt": item.downloaded_at,
            "sha256": item.sha256,
        }
        for item in artifacts
    )
    return UniverseAudit(
        datetime.now(UTC),
        {
            "target": NSE_2000_SIZE,
            "minimumClose": MIN_PRICE,
            "sessions": 20,
            "recentListingDays": 365,
        },
        metadata,
        tuple(sorted(current & previous)),
        tuple(sorted(current - previous)),
        removed,
        removal_reasons,
        selection.rejected,
        selection.members,
    )


__all__ = [
    "BHAVCOPY_URL",
    "BROAD_PRESETS",
    "INDEX_PRESETS",
    "MAIN_BOARD_URL",
    "MII_URL",
    "PRESETS_BY_SLUG",
    "SECTORAL_PRESETS",
    "EquityInstrument",
    "IndexMember",
    "ListedSecurity",
    "MarketSnapshot",
    "MiiSecurity",
    "PresetDefinition",
    "Rejection",
    "SourceArtifact",
    "Trade",
    "UniverseAudit",
    "UniverseMember",
    "UniverseSelection",
    "UniverseSourceError",
    "build_audit",
    "constituent_url",
    "derived_industries",
    "download_index",
    "download_market_snapshot",
    "parse_bhavcopy",
    "parse_index_constituents",
    "parse_main_board",
    "parse_mii_security",
    "select_nse2000",
]
