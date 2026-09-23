"""Download, validate, and prepare source-backed watchlist presets."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx

from app.services.market_universe import (
    BHAVCOPY_URL,
    BROAD_PRESETS,
    INDEX_PRESETS,
    MAIN_BOARD_URL,
    MII_URL,
    PRESETS_BY_SLUG,
    SECTORAL_PRESETS,
    IndexMember,
    PresetDefinition,
    SourceArtifact,
    UniverseAudit,
    UniverseSourceError,
    build_audit,
    constituent_url,
    derived_industries,
    parse_bhavcopy,
    parse_index_constituents,
    parse_main_board,
    parse_mii_security,
    select_nse2000,
)

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; PurpleScanner/1.0)",
    "Referer": "https://www.niftyindices.com/",
}
_INDUSTRY_PREFIX = "industry-"
_ARTIFACT_ROOT = Path(__file__).resolve().parents[4] / ".artifacts" / "watchlist-audits"
_UPSTOX_MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    slug: str
    name: str
    group: Literal["custom", "broad", "sectoral", "industry"]
    provenance: Literal["screened", "official", "derived"]
    description: str
    price_filtered: bool


@dataclass(frozen=True, slots=True)
class PreparedPreset:
    slug: str
    name: str
    instrument_keys: tuple[str, ...]
    artifacts: tuple[SourceArtifact, ...]
    audit: UniverseAudit | None = None


def instrument_master_artifact(
    instruments: list[Any], url: str = _UPSTOX_MASTER_URL
) -> SourceArtifact:
    """Freeze the exact active provider rows used for constituent resolution."""
    rows = [
        {
            "active": bool(item.active),
            "instrumentKey": item.instrument_key,
            "instrumentType": item.instrument_type,
            "isin": item.isin,
            "segment": item.segment,
            "symbol": item.symbol,
        }
        for item in instruments
    ]
    rows.sort(key=lambda row: row["instrumentKey"])
    content = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return SourceArtifact.create("upstox-active-nse-equity-master", url, content)


def _industry_slug(industry: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", industry.lower()).strip("-")
    if not value:
        raise UniverseSourceError("industry name cannot produce an empty slug")
    return f"{_INDUSTRY_PREFIX}{value}"


def _index_catalog_entry(preset: PresetDefinition) -> CatalogEntry:
    return CatalogEntry(
        slug=preset.slug,
        name=preset.name,
        group=preset.group,
        provenance="official",
        description=f"Exact constituents published by NSE Indices for {preset.name}.",
        price_filtered=False,
    )


class OfficialPresetSource:
    """One HTTP client used to build an internally consistent source snapshot."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._owned = client is None
        self.client = client or httpx.Client(
            headers=_HEADERS,
            follow_redirects=True,
            timeout=30,
        )
        self._index_cache: dict[
            str, tuple[tuple[SourceArtifact, ...], tuple[IndexMember, ...]]
        ] = {}
        self._main_board_cache: tuple[SourceArtifact, tuple[Any, ...]] | None = None

    def close(self) -> None:
        if self._owned:
            self.client.close()

    def _get(self, name: str, url: str, source_date: date | None = None) -> SourceArtifact:
        try:
            response = self.client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise UniverseSourceError(f"could not download {name} from {url}: {exc}") from exc
        return SourceArtifact.create(name, url, response.content, source_date)

    def index(
        self, preset: PresetDefinition
    ) -> tuple[tuple[SourceArtifact, ...], tuple[IndexMember, ...]]:
        cached = self._index_cache.get(preset.slug)
        if cached is not None:
            return cached
        page = self._get(f"{preset.slug}:page", preset.page_url)
        csv_url = constituent_url(page.content, preset.page_url)
        data = self._get(preset.slug, csv_url)
        result = ((page, data), parse_index_constituents(data.content))
        self._index_cache[preset.slug] = result
        return result

    def main_board(self) -> tuple[SourceArtifact, tuple[Any, ...]]:
        if self._main_board_cache is None:
            artifact = self._get("nse-main-board", MAIN_BOARD_URL)
            self._main_board_cache = (artifact, parse_main_board(artifact.content))
        return self._main_board_cache

    def trading_snapshot(
        self, today: date | None = None
    ) -> tuple[
        tuple[SourceArtifact, ...],
        tuple[Any, ...],
        tuple[Any, ...],
        tuple[tuple[Any, ...], ...],
        date,
    ]:
        main, main_board = self.main_board()
        bhav_artifacts: list[SourceArtifact] = []
        bhavcopies: list[tuple[Any, ...]] = []
        cursor = today or datetime.now(UTC).date()
        for offset in range(46):
            session = cursor - timedelta(days=offset)
            url = BHAVCOPY_URL.format(date=session)
            try:
                response = self.client.get(url)
                if response.status_code == 404:
                    continue
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise UniverseSourceError(f"could not probe NSE bhavcopy {url}: {exc}") from exc
            artifact = SourceArtifact.create(f"bhavcopy-{session}", url, response.content, session)
            trades = parse_bhavcopy(artifact.content, expected_session=session)
            if not trades:
                raise UniverseSourceError(f"bhavcopy for {session} contained no trades")
            bhav_artifacts.append(artifact)
            bhavcopies.append(trades)
            if len(bhavcopies) == 20:
                break
        if len(bhavcopies) != 20:
            raise UniverseSourceError("could not find 20 completed NSE-session bhavcopies")
        latest = max(artifact.source_date for artifact in bhav_artifacts if artifact.source_date)
        if cursor - latest > timedelta(days=4):
            raise UniverseSourceError(f"latest official NSE session {latest} is stale")
        mii = self._get("nse-mii-security", MII_URL.format(date=latest), latest)
        securities = parse_mii_security(mii.content)
        return (main, mii, *bhav_artifacts), main_board, securities, tuple(bhavcopies), latest


def _instrument_maps(instruments: list[Any]) -> tuple[dict[str, list[Any]], dict[str, list[Any]]]:
    by_isin: dict[str, list[Any]] = {}
    by_symbol: dict[str, list[Any]] = {}
    for instrument in instruments:
        if instrument.isin:
            by_isin.setdefault(instrument.isin.upper(), []).append(instrument)
        by_symbol.setdefault(instrument.symbol.upper(), []).append(instrument)
    return by_isin, by_symbol


def _resolve_exact_index(
    members: tuple[IndexMember, ...], instruments: list[Any], main_board: tuple[Any, ...]
) -> tuple[tuple[str, ...], tuple[dict[str, str], ...]]:
    by_isin, _by_symbol = _instrument_maps(instruments)
    main_by_symbol: dict[str, list[Any]] = {}
    for security in main_board:
        main_by_symbol.setdefault(security.symbol.upper(), []).append(security)
    keys: list[str] = []
    reconciled: list[dict[str, str]] = []
    for member in members:
        if not member.isin:
            raise UniverseSourceError(f"official constituent {member.symbol} has no ISIN")
        matches = by_isin.get(member.isin.upper(), [])
        if not matches:
            current = main_by_symbol.get(member.symbol.upper(), [])
            if len(current) == 1:
                matches = by_isin.get(current[0].isin.upper(), [])
                if len(matches) == 1:
                    reconciled.append(
                        {
                            "symbol": member.symbol,
                            "publishedIndexIsin": member.isin.upper(),
                            "currentNseMainBoardIsin": current[0].isin.upper(),
                        }
                    )
        if len(matches) != 1:
            raise UniverseSourceError(
                f"official constituent {member.symbol} maps to {len(matches)} active instruments"
            )
        keys.append(matches[0].instrument_key)
    if len(set(keys)) != len(keys):
        raise UniverseSourceError("official constituent mapping produced duplicate instruments")
    return tuple(keys), tuple(reconciled)


def _reconciliation_artifact(
    slug: str,
    reconciled: tuple[dict[str, str], ...],
    main_artifact: SourceArtifact,
) -> SourceArtifact | None:
    if not reconciled:
        return None
    content = json.dumps(
        {
            "basis": "symbol matched uniquely in the current official NSE main-board list",
            "mainBoardSha256": main_artifact.sha256,
            "reconciled": reconciled,
        },
        indent=2,
        sort_keys=True,
    ).encode("utf-8")
    return SourceArtifact.create(
        f"{slug}:isin-reconciliation",
        f"{main_artifact.url}#isin-reconciliation",
        content,
    )


def catalog(source: OfficialPresetSource) -> tuple[CatalogEntry, ...]:
    custom = CatalogEntry(
        "nse2000",
        "NSE 2000",
        "custom",
        "screened",
        "2,000 active NSE company shares ranked by official traded value.",
        True,
    )
    _artifacts, total_market = source.index(PRESETS_BY_SLUG["nifty-total-market"])
    industries = sorted({member.industry for member in total_market if member.industry})
    derived = tuple(
        CatalogEntry(
            _industry_slug(industry),
            f"Industry: {industry} (Nifty Total Market)",
            "industry",
            "derived",
            f"Price-filtered {industry} members derived from Nifty Total Market.",
            True,
        )
        for industry in industries
    )
    return (
        custom,
        *(_index_catalog_entry(item) for item in BROAD_PRESETS),
        *(_index_catalog_entry(item) for item in SECTORAL_PRESETS),
        *derived,
    )


def _prepare_screened(
    source: OfficialPresetSource,
    instruments: list[Any],
    previous_instruments: tuple[Any, ...] = (),
) -> tuple[PreparedPreset, tuple[IndexMember, ...], tuple[SourceArtifact, tuple[Any, ...]]]:
    trading_artifacts, main, mii, bhavcopies, as_of = source.trading_snapshot()
    total_artifacts, total_market = source.index(PRESETS_BY_SLUG["nifty-total-market"])
    important_artifacts: list[SourceArtifact] = []
    important_isins: set[str] = set()
    for slug in ("nifty100", "nifty500"):
        artifacts, members = source.index(PRESETS_BY_SLUG[slug])
        important_artifacts.extend(artifacts)
        important_isins.update(member.isin for member in members if member.isin)
    selection = select_nse2000(
        main,
        mii,
        bhavcopies,
        instruments,
        total_market_isins=(member.isin for member in total_market if member.isin),
        important_isins=important_isins,
        as_of=as_of,
    )
    artifacts = (*trading_artifacts, *total_artifacts, *important_artifacts)
    audit = build_audit(selection, artifacts, previous_instruments)
    return (
        PreparedPreset(
            "nse2000",
            "NSE 2000",
            tuple(member.instrument_key for member in selection.members),
            tuple(artifacts),
            audit,
        ),
        total_market,
        (trading_artifacts[0], main),
    )


def prepare_preset(
    slug: str,
    instruments: list[Any],
    *,
    previous_instruments: tuple[Any, ...] = (),
    source: OfficialPresetSource | None = None,
) -> PreparedPreset:
    own_source = source is None
    current = source or OfficialPresetSource()
    try:
        if slug == "nse2000":
            prepared, _total_market, _main = _prepare_screened(
                current, instruments, previous_instruments
            )
            return prepared
        if slug.startswith(_INDUSTRY_PREFIX):
            screened, total_market, _main = _prepare_screened(
                current, instruments, previous_instruments
            )
            eligible = (
                {member.isin for member in screened.audit.members} if screened.audit else set()
            )
            groups = derived_industries(total_market, eligible)
            matches = [
                (industry, members)
                for industry, members in groups.items()
                if _industry_slug(industry) == slug
            ]
            if len(matches) != 1:
                raise UniverseSourceError(f"industry preset {slug!r} does not exist")
            industry, members = matches[0]
            keys_by_isin, _ = _instrument_maps(instruments)
            keys = tuple(
                keys_by_isin[member.isin][0].instrument_key for member in members if member.isin
            )
            return PreparedPreset(
                slug,
                f"Industry: {industry} (Nifty Total Market)",
                keys,
                screened.artifacts,
            )
        preset = PRESETS_BY_SLUG.get(slug)
        if preset is None:
            raise UniverseSourceError(f"watchlist preset {slug!r} does not exist")
        artifacts, members = current.index(preset)
        main_artifact, main_board = current.main_board()
        keys, reconciled = _resolve_exact_index(members, instruments, main_board)
        reconciliation = _reconciliation_artifact(slug, reconciled, main_artifact)
        return PreparedPreset(
            slug,
            preset.name,
            keys,
            (*artifacts, main_artifact, *((reconciliation,) if reconciliation else ())),
        )
    finally:
        if own_source:
            current.close()


def prepare_all_presets(
    instruments: list[Any],
    *,
    previous_by_slug: dict[str, tuple[Any, ...]] | None = None,
    source: OfficialPresetSource | None = None,
    skip_unresolved_official: bool = False,
) -> tuple[tuple[PreparedPreset, ...], dict[str, str]]:
    """Prepare the full catalog from one shared, immutable market snapshot."""
    previous = previous_by_slug or {}
    own_source = source is None
    current = source or OfficialPresetSource()
    try:
        screened, total_market, (main_artifact, main_board) = _prepare_screened(
            current,
            instruments,
            previous.get("nse2000", ()),
        )
        prepared: list[PreparedPreset] = [screened]
        skipped: dict[str, str] = {}
        for definition in (*BROAD_PRESETS, *SECTORAL_PRESETS):
            artifacts, members = current.index(definition)
            try:
                keys, reconciled = _resolve_exact_index(members, instruments, main_board)
                reconciliation = _reconciliation_artifact(
                    definition.slug, reconciled, main_artifact
                )
                prepared.append(
                    PreparedPreset(
                        definition.slug,
                        definition.name,
                        keys,
                        (
                            *artifacts,
                            main_artifact,
                            *((reconciliation,) if reconciliation else ()),
                        ),
                    )
                )
            except UniverseSourceError as exc:
                if not skip_unresolved_official:
                    raise
                skipped[definition.slug] = str(exc)
        eligible = {member.isin for member in screened.audit.members} if screened.audit else set()
        keys_by_isin, _ = _instrument_maps(instruments)
        for industry, members in derived_industries(total_market, eligible).items():
            keys = tuple(
                keys_by_isin[member.isin][0].instrument_key for member in members if member.isin
            )
            prepared.append(
                PreparedPreset(
                    _industry_slug(industry),
                    f"Industry: {industry} (Nifty Total Market)",
                    keys,
                    screened.artifacts,
                )
            )
        return tuple(prepared), skipped
    finally:
        if own_source:
            current.close()


def write_audit(prepared: PreparedPreset, root: Path = _ARTIFACT_ROOT) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = root / f"{timestamp}-{prepared.slug}"
    target.mkdir(parents=True, exist_ok=False)
    sources = target / "sources"
    sources.mkdir()
    metadata: list[dict[str, Any]] = []
    for index, artifact in enumerate(prepared.artifacts, 1):
        suffix = Path(artifact.url).suffix or ".bin"
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", artifact.name)
        filename = f"{index:02d}-{safe_name}{suffix}"
        (sources / filename).write_bytes(artifact.content)
        metadata.append(
            {
                "name": artifact.name,
                "url": artifact.url,
                "sourceDate": str(artifact.source_date) if artifact.source_date else None,
                "downloadedAt": artifact.downloaded_at.isoformat(),
                "sha256": artifact.sha256,
                "file": f"sources/{filename}",
            }
        )
    payload: dict[str, Any] = {
        "slug": prepared.slug,
        "name": prepared.name,
        "instrumentKeys": list(prepared.instrument_keys),
        "sources": metadata,
    }
    if prepared.audit:
        payload["audit"] = json.loads(prepared.audit.json_bytes())
        (target / "audit.csv").write_bytes(prepared.audit.csv_bytes())
    (target / "audit.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return target / "audit.json"


def write_batch_snapshot(
    prepared: tuple[PreparedPreset, ...],
    root: Path = _ARTIFACT_ROOT,
    *,
    skipped: dict[str, str] | None = None,
) -> Path:
    """Persist one deduplicated source snapshot and every validated membership."""
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = root / f"{timestamp}-all-presets"
    target.mkdir(parents=True, exist_ok=False)
    sources = target / "sources"
    sources.mkdir()
    unique: dict[str, SourceArtifact] = {}
    for item in prepared:
        for artifact in item.artifacts:
            unique.setdefault(artifact.sha256, artifact)
    source_rows: list[dict[str, Any]] = []
    for index, artifact in enumerate(unique.values(), 1):
        suffix = Path(artifact.url).suffix or ".bin"
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", artifact.name)
        filename = f"{index:03d}-{safe_name}{suffix}"
        (sources / filename).write_bytes(artifact.content)
        source_rows.append(
            {
                "name": artifact.name,
                "url": artifact.url,
                "sourceDate": str(artifact.source_date) if artifact.source_date else None,
                "downloadedAt": artifact.downloaded_at.isoformat(),
                "sha256": artifact.sha256,
                "file": f"sources/{filename}",
            }
        )
    preset_rows = []
    for item in prepared:
        row: dict[str, Any] = {
            "slug": item.slug,
            "name": item.name,
            "instrumentKeys": list(item.instrument_keys),
            "sourceRefs": sorted({artifact.sha256 for artifact in item.artifacts}),
        }
        if item.audit:
            row["audit"] = json.loads(item.audit.json_bytes())
            (target / f"{item.slug}-audit.csv").write_bytes(item.audit.csv_bytes())
        preset_rows.append(row)
    payload = {
        "generatedAt": datetime.now(UTC).isoformat(),
        "obsoletePresetSlugs": ["nse5000"],
        "instrumentMasterSha256": next(
            (
                artifact.sha256
                for artifact in unique.values()
                if artifact.name == "upstox-active-nse-equity-master"
            ),
            None,
        ),
        "sources": source_rows,
        "presets": preset_rows,
        "skipped": skipped or {},
    }
    path = target / "batch.json"
    batch_bytes = json.dumps(payload, indent=2).encode("utf-8")
    path.write_bytes(batch_bytes)
    (target / "batch.sha256").write_text(
        hashlib.sha256(batch_bytes).hexdigest() + "\n", encoding="ascii"
    )
    return path


def load_batch_snapshot(path: Path, expected_sha256: str) -> dict[str, Any]:
    """Load a snapshot only after every retained source file matches its hash."""
    try:
        batch_bytes = path.read_bytes()
    except OSError as exc:
        raise UniverseSourceError(f"preset snapshot is missing: {path}") from exc
    actual_sha256 = hashlib.sha256(batch_bytes).hexdigest()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256.lower()):
        raise UniverseSourceError("an exact 64-character batch SHA256 is required")
    if actual_sha256 != expected_sha256.lower():
        raise UniverseSourceError("preset snapshot checksum does not match the reviewed batch")
    try:
        payload = json.loads(batch_bytes)
        sources = payload["sources"]
        presets = payload["presets"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise UniverseSourceError(f"invalid preset snapshot {path}: {exc}") from exc
    if not isinstance(sources, list) or not isinstance(presets, list) or not presets:
        raise UniverseSourceError("preset snapshot has no sources or presets")
    try:
        generated_at = datetime.fromisoformat(payload["generatedAt"])
    except (KeyError, TypeError, ValueError) as exc:
        raise UniverseSourceError("preset snapshot has an invalid generatedAt") from exc
    if generated_at.tzinfo is None or datetime.now(UTC) - generated_at > timedelta(days=4):
        raise UniverseSourceError("preset snapshot is stale")
    source_hashes: set[str] = set()
    root = path.parent.resolve()
    for row in sources:
        source_path = (path.parent / row["file"]).resolve()
        if not source_path.is_relative_to(root):
            raise UniverseSourceError("snapshot source path escapes the snapshot directory")
        try:
            digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
        except OSError as exc:
            raise UniverseSourceError(f"snapshot source is missing: {source_path}") from exc
        if digest != row["sha256"]:
            raise UniverseSourceError(f"snapshot source checksum changed: {source_path}")
        source_hashes.add(digest)
    master_sha = payload.get("instrumentMasterSha256")
    if not isinstance(master_sha, str) or master_sha not in source_hashes:
        raise UniverseSourceError("preset snapshot does not bind the Upstox instrument master")

    expected_indexes = {preset.slug: preset.name for preset in INDEX_PRESETS}
    seen_slugs: set[str] = set()
    for row in presets:
        slug = row.get("slug")
        name = row.get("name")
        keys = row.get("instrumentKeys")
        refs = row.get("sourceRefs")
        if not isinstance(slug, str) or not slug or slug in seen_slugs:
            raise UniverseSourceError("preset snapshot contains an invalid or duplicate slug")
        seen_slugs.add(slug)
        if slug == "nse2000":
            if name != "NSE 2000" or not isinstance(keys, list) or len(keys) != 2000:
                raise UniverseSourceError("preset snapshot does not contain an exact NSE 2000")
        elif slug in expected_indexes:
            if name != expected_indexes[slug]:
                raise UniverseSourceError(f"preset snapshot has the wrong name for {slug}")
        elif not slug.startswith(_INDUSTRY_PREFIX) or not str(name).startswith("Industry: "):
            raise UniverseSourceError(f"preset snapshot contains unknown preset {slug!r}")
        if not isinstance(keys, list) or not keys or len(keys) != len(set(keys)):
            raise UniverseSourceError(f"preset {slug} contains empty or duplicate instrument keys")
        if len(keys) > 5000 or any(not isinstance(key, str) or not key for key in keys):
            raise UniverseSourceError(f"preset {slug} contains invalid instrument keys")
        if not isinstance(refs, list) or not refs or not set(refs) <= source_hashes:
            raise UniverseSourceError(f"preset {slug} has invalid source references")
    skipped = payload.get("skipped", {})
    if not isinstance(skipped, dict) or any(
        slug not in expected_indexes or not isinstance(reason, str) or not reason
        for slug, reason in skipped.items()
    ):
        raise UniverseSourceError("preset snapshot has invalid skipped-index metadata")
    emitted_indexes = seen_slugs & set(expected_indexes)
    if emitted_indexes | set(skipped) != set(expected_indexes):
        raise UniverseSourceError("preset snapshot does not account for every official index")
    if payload.get("obsoletePresetSlugs") != ["nse5000"]:
        raise UniverseSourceError("preset snapshot has invalid obsolete-preset metadata")
    return payload


__all__ = [
    "CatalogEntry",
    "OfficialPresetSource",
    "PreparedPreset",
    "catalog",
    "instrument_master_artifact",
    "load_batch_snapshot",
    "prepare_all_presets",
    "prepare_preset",
    "write_audit",
    "write_batch_snapshot",
]
