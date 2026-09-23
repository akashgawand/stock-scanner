"""Create a reviewable preset snapshot, then atomically apply that exact snapshot."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.db.repositories import InstrumentRepo, WatchlistRepo  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.services.instrument_service import refresh_instruments  # noqa: E402
from app.services.market_universe import UniverseSourceError  # noqa: E402
from app.services.preset_refresh import (  # noqa: E402
    instrument_master_artifact,
    load_batch_snapshot,
    prepare_all_presets,
    write_batch_snapshot,
)
from app.services.sync_service import build_upstox_provider  # noqa: E402


async def refresh_master() -> None:
    """Refresh the public provider master before producing a review batch."""
    with session_scope() as session:
        provider = build_upstox_provider(session, require_token=False)
        try:
            outcome = await refresh_instruments(session, provider)
        finally:
            await provider.aclose()
    print(
        f"Refreshed {outcome.stored}/{outcome.total} supported instruments; "
        f"deactivated {outcome.deactivated}; as of {outcome.refreshed_at.isoformat()}"
    )


def dry_run_all() -> Path:
    with session_scope() as session:
        instruments = InstrumentRepo(session).active_nse_equities()
        repo = WatchlistRepo(session)
        previous: dict[str, tuple[object, ...]] = {}
        for watchlist in repo.list_all():
            if not watchlist.preset_slug:
                continue
            previous[watchlist.preset_slug] = tuple(repo.instruments(watchlist.id))
        prepared, skipped = prepare_all_presets(
            instruments,
            previous_by_slug=previous,
            skip_unresolved_official=True,
        )
        master = instrument_master_artifact(instruments)
        prepared = tuple(
            type(item)(
                item.slug,
                item.name,
                item.instrument_keys,
                (*item.artifacts, master),
                item.audit,
            )
            for item in prepared
        )
        snapshot = write_batch_snapshot(prepared, skipped=skipped)
        digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    print(f"Prepared {len(prepared)} presets; skipped {len(skipped)}: {snapshot}")
    print(f"Batch SHA256: {digest}")
    for slug, reason in skipped.items():
        print(f"  skipped {slug}: {reason}")
    return snapshot


def apply_snapshot(path: Path, expected_sha256: str) -> None:
    payload = load_batch_snapshot(path.resolve(), expected_sha256)
    rows = payload["presets"]
    slugs = [str(row["slug"]) for row in rows]
    if len(slugs) != len(set(slugs)):
        raise UniverseSourceError("preset snapshot contains duplicate slugs")
    nse2000 = next((row for row in rows if row["slug"] == "nse2000"), None)
    if nse2000 is None or len(nse2000["instrumentKeys"]) != 2000:
        raise UniverseSourceError("preset snapshot does not contain an exact NSE 2000")

    with session_scope() as session:
        instruments = InstrumentRepo(session).active_nse_equities()
        current_master = instrument_master_artifact(instruments)
        if current_master.sha256 != payload["instrumentMasterSha256"]:
            raise UniverseSourceError(
                "active Upstox instrument master changed after the snapshot was reviewed"
            )
        active_keys = {item.instrument_key for item in instruments}
        requested = {
            key for row in rows for key in row.get("instrumentKeys", []) if isinstance(key, str)
        }
        missing = sorted(requested - active_keys)
        if missing:
            raise UniverseSourceError(
                f"snapshot contains {len(missing)} instruments no longer active in the master"
            )
        repo = WatchlistRepo(session)
        targets = []
        for row in rows:
            slug = str(row["slug"])
            name = str(row["name"])
            keys = tuple(str(key) for key in row["instrumentKeys"])
            watchlist = repo.get_by_preset_slug(slug)
            name_match = repo.get_by_name(name)
            if watchlist is None and name_match is not None:
                raise UniverseSourceError(f"saved universe name collision: {name!r}")
            targets.append((watchlist, slug, name, keys))
        for watchlist, slug, name, keys in targets:
            if watchlist is None:
                watchlist = repo.create(name, preset_slug=slug)
            else:
                watchlist.name = name
            repo.set_instruments(watchlist.id, keys)
        for slug in payload["obsoletePresetSlugs"]:
            obsolete = repo.get_by_preset_slug(slug)
            if obsolete is not None:
                repo.delete(obsolete.id)
    print(f"Applied {len(rows)} presets from {path.resolve()}")
    for slug, reason in payload.get("skipped", {}).items():
        print(f"  still unavailable; retry later: {slug}: {reason}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("refresh-master", help="refresh the public Upstox instrument master")
    subparsers.add_parser("dry-run-all", help="download, validate, and write a batch snapshot")
    apply_parser = subparsers.add_parser("apply", help="atomically apply a reviewed snapshot")
    apply_parser.add_argument("snapshot", type=Path)
    apply_parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        if args.command == "refresh-master":
            asyncio.run(refresh_master())
        elif args.command == "dry-run-all":
            dry_run_all()
        else:
            apply_snapshot(args.snapshot, args.sha256)
    except UniverseSourceError as exc:
        raise SystemExit(f"Preset refresh refused: {exc}") from exc


if __name__ == "__main__":
    main()
