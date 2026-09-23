"""Validate and atomically install the portable preset-watchlist seed."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.db.repositories import InstrumentRepo, WatchlistRepo
from app.services.instrument_service import instruments_stale
from app.services.market_universe import INDEX_PRESETS, UniverseSourceError

SEED_FORMAT_VERSION = 1
OBSOLETE_PRESETS = ["nse5000"]
APPROVED_SOURCE_BATCH_SHA256 = "6c2802218105060bac6ad8de3bb6c8bed4872f5540fa0f682aad08f95b62a029"
APPROVED_SEED_DATA_SHA256 = "d490b1c28e9596831bca1d8649a49900baf060127a0a358f243f035fe5e528b7"
SKIPPED_PRESETS = {"nifty500-healthcare"}
INDUSTRY_PRESETS = {
    "industry-automobile-and-auto-components": (
        "Industry: Automobile and Auto Components (Nifty Total Market)"
    ),
    "industry-capital-goods": "Industry: Capital Goods (Nifty Total Market)",
    "industry-chemicals": "Industry: Chemicals (Nifty Total Market)",
    "industry-construction": "Industry: Construction (Nifty Total Market)",
    "industry-construction-materials": "Industry: Construction Materials (Nifty Total Market)",
    "industry-consumer-durables": "Industry: Consumer Durables (Nifty Total Market)",
    "industry-consumer-services": "Industry: Consumer Services (Nifty Total Market)",
    "industry-diversified": "Industry: Diversified (Nifty Total Market)",
    "industry-fast-moving-consumer-goods": (
        "Industry: Fast Moving Consumer Goods (Nifty Total Market)"
    ),
    "industry-financial-services": "Industry: Financial Services (Nifty Total Market)",
    "industry-forest-materials": "Industry: Forest Materials (Nifty Total Market)",
    "industry-healthcare": "Industry: Healthcare (Nifty Total Market)",
    "industry-information-technology": "Industry: Information Technology (Nifty Total Market)",
    "industry-media-entertainment-publication": (
        "Industry: Media Entertainment & Publication (Nifty Total Market)"
    ),
    "industry-metals-mining": "Industry: Metals & Mining (Nifty Total Market)",
    "industry-oil-gas-consumable-fuels": (
        "Industry: Oil Gas & Consumable Fuels (Nifty Total Market)"
    ),
    "industry-power": "Industry: Power (Nifty Total Market)",
    "industry-realty": "Industry: Realty (Nifty Total Market)",
    "industry-services": "Industry: Services (Nifty Total Market)",
    "industry-telecommunication": "Industry: Telecommunication (Nifty Total Market)",
    "industry-textiles": "Industry: Textiles (Nifty Total Market)",
    "industry-utilities": "Industry: Utilities (Nifty Total Market)",
}


@dataclass(frozen=True, slots=True)
class SeedResult:
    created: int
    updated: int
    deleted: int
    presets: int
    memberships: int


def _data_digest(payload: dict[str, Any]) -> str:
    protected = {
        "formatVersion": payload.get("formatVersion"),
        "generatedAt": payload.get("generatedAt"),
        "obsoletePresetSlugs": payload.get("obsoletePresetSlugs"),
        "presets": payload.get("presets"),
        "securities": payload.get("securities"),
        "skipped": payload.get("skipped"),
        "sourceBatchSha256": payload.get("sourceBatchSha256"),
    }
    encoded = json.dumps(protected, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_seed(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UniverseSourceError(f"invalid watchlist seed {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise UniverseSourceError("watchlist seed root must be an object")
    validate_seed(payload)
    return payload


def validate_seed(payload: dict[str, Any]) -> None:
    if payload.get("formatVersion") != SEED_FORMAT_VERSION:
        raise UniverseSourceError("unsupported watchlist seed format")
    digest = payload.get("dataSha256")
    if digest != APPROVED_SEED_DATA_SHA256 or digest != _data_digest(payload):
        raise UniverseSourceError("watchlist seed data checksum changed")
    if payload.get("obsoletePresetSlugs") != OBSOLETE_PRESETS:
        raise UniverseSourceError("watchlist seed has invalid obsolete-preset metadata")
    source_digest = payload.get("sourceBatchSha256")
    if source_digest != APPROVED_SOURCE_BATCH_SHA256:
        raise UniverseSourceError("watchlist seed is not from the approved source batch")
    try:
        generated_at = datetime.fromisoformat(payload["generatedAt"])
    except (KeyError, TypeError, ValueError) as exc:
        raise UniverseSourceError("watchlist seed has an invalid generation time") from exc
    if generated_at.tzinfo is None:
        raise UniverseSourceError("watchlist seed generation time must include a timezone")

    rows = payload.get("presets")
    securities = payload.get("securities")
    skipped = payload.get("skipped")
    if (
        not isinstance(rows, list)
        or not rows
        or not isinstance(securities, list)
        or not securities
        or not isinstance(skipped, dict)
    ):
        raise UniverseSourceError("watchlist seed has no presets or skipped-index metadata")
    security_isins: set[str] = set()
    for security in securities:
        if not isinstance(security, dict):
            raise UniverseSourceError("watchlist seed contains malformed security metadata")
        isin = security.get("isin")
        symbol = security.get("sourceSymbol")
        if (
            not isinstance(isin, str)
            or not re.fullmatch(r"IN[A-Z0-9]{10}", isin)
            or isin in security_isins
            or not isinstance(symbol, str)
            or not symbol
        ):
            raise UniverseSourceError("watchlist seed contains invalid or duplicate securities")
        security_isins.add(isin)
    expected_indexes = {preset.slug: preset.name for preset in INDEX_PRESETS}
    seen_slugs: set[str] = set()
    seen_names: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise UniverseSourceError("watchlist seed contains a malformed preset")
        slug = row.get("slug")
        name = row.get("name")
        member_isins = row.get("memberIsins")
        if (
            not isinstance(slug, str)
            or not slug
            or slug in seen_slugs
            or not isinstance(name, str)
            or not name
            or name in seen_names
        ):
            raise UniverseSourceError("watchlist seed contains duplicate or invalid identities")
        if (
            not isinstance(member_isins, list)
            or not member_isins
            or len(member_isins) != len(set(member_isins))
        ):
            raise UniverseSourceError(f"watchlist seed preset {slug} has empty or duplicate ISINs")
        if len(member_isins) > 5000 or any(isin not in security_isins for isin in member_isins):
            raise UniverseSourceError(f"watchlist seed preset {slug} has invalid ISINs")
        if slug == "nse2000":
            if name != "NSE 2000" or len(member_isins) != 2000:
                raise UniverseSourceError("watchlist seed does not contain an exact NSE 2000")
        elif slug in expected_indexes:
            if name != expected_indexes[slug]:
                raise UniverseSourceError(f"watchlist seed has the wrong name for {slug}")
        elif not slug.startswith("industry-") or not name.startswith("Industry: "):
            raise UniverseSourceError(f"watchlist seed contains unknown preset {slug!r}")
        seen_slugs.add(slug)
        seen_names.add(name)

    if any(
        slug not in expected_indexes or not isinstance(reason, str) or not reason
        for slug, reason in skipped.items()
    ):
        raise UniverseSourceError("watchlist seed has invalid skipped-index metadata")
    if (seen_slugs & set(expected_indexes)) | set(skipped) != set(expected_indexes):
        raise UniverseSourceError("watchlist seed does not account for every official index")
    expected_identities = {
        "nse2000": "NSE 2000",
        **{slug: name for slug, name in expected_indexes.items() if slug not in SKIPPED_PRESETS},
        **INDUSTRY_PRESETS,
    }
    actual_identities = {row["slug"]: row["name"] for row in rows}
    if actual_identities != expected_identities or set(skipped) != SKIPPED_PRESETS:
        raise UniverseSourceError("watchlist seed does not contain the exact approved catalog")
    used_isins = {isin for row in rows for isin in row["memberIsins"]}
    if used_isins != security_isins:
        raise UniverseSourceError("watchlist seed security table does not match its memberships")


def seed_watchlists(session: Session, payload: dict[str, Any]) -> SeedResult:
    """Upsert the validated seed by stable slug; the caller owns the transaction."""
    validate_seed(payload)
    if instruments_stale(session):
        raise UniverseSourceError("instrument master is stale; refresh it first")
    rows: list[dict[str, Any]] = payload["presets"]
    by_isin: dict[str, list[Any]] = {}
    for instrument in InstrumentRepo(session).active_nse_equities():
        if instrument.isin:
            by_isin.setdefault(instrument.isin.upper(), []).append(instrument)
    requested = {isin for row in rows for isin in row["memberIsins"]}
    unresolved = sorted(isin for isin in requested if len(by_isin.get(isin, ())) != 1)
    if unresolved:
        sample = ", ".join(unresolved[:5])
        raise UniverseSourceError(
            f"instrument master cannot uniquely resolve {len(unresolved)} seed ISINs "
            f"({sample}); refresh it first"
        )

    repo = WatchlistRepo(session)
    targets = []
    for row in rows:
        watchlist = repo.get_by_preset_slug(row["slug"])
        name_match = repo.get_by_name(row["name"])
        if watchlist is None and name_match is not None:
            raise UniverseSourceError(f"saved universe name collision: {row['name']!r}")
        resolved = tuple(by_isin[isin][0] for isin in row["memberIsins"])
        if (row["slug"] == "nse2000" or row["slug"].startswith("industry-")) and any(
            item.instrument_type.upper() != "EQ" for item in resolved
        ):
            raise UniverseSourceError(f"screened preset {row['slug']} contains a non-EQ series")
        keys = tuple(item.instrument_key for item in resolved)
        targets.append((watchlist, row, keys))

    created = updated = deleted = memberships = 0
    for watchlist, row, keys in targets:
        if watchlist is None:
            watchlist = repo.create(row["name"], preset_slug=row["slug"])
            created += 1
        else:
            watchlist.name = row["name"]
            updated += 1
        memberships += repo.set_instruments(watchlist.id, keys)
    for slug in payload["obsoletePresetSlugs"]:
        obsolete = repo.get_by_preset_slug(slug)
        if obsolete is not None and repo.delete(obsolete.id):
            deleted += 1
    return SeedResult(created, updated, deleted, len(rows), memberships)


__all__ = ["SeedResult", "load_seed", "seed_watchlists", "validate_seed"]
