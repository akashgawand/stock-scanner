"""Seed every reviewed watchlist preset into a server database."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.db.session import session_scope  # noqa: E402
from app.services.instrument_service import refresh_instruments  # noqa: E402
from app.services.market_universe import UniverseSourceError  # noqa: E402
from app.services.sync_service import build_upstox_provider  # noqa: E402
from app.services.watchlist_seed import load_seed, seed_watchlists  # noqa: E402

DEFAULT_SEED = SERVICE_ROOT / "seeds" / "watchlist_presets.json"


async def _refresh_master() -> None:
    with session_scope() as session:
        provider = build_upstox_provider(session, require_token=False)
        try:
            outcome = await refresh_instruments(session, provider)
        finally:
            await provider.aclose()
    print(f"Refreshed instrument master: {outcome.stored}/{outcome.total} supported rows")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    parser.add_argument(
        "--refresh-master",
        action="store_true",
        help="download the public Upstox master before seeding",
    )
    parser.add_argument("--check", action="store_true", help="validate without writing")
    args = parser.parse_args()
    try:
        payload = load_seed(args.seed.resolve())
        if args.check:
            print(f"Validated {len(payload['presets'])} presets in {args.seed.resolve()}")
            return
        if args.refresh_master:
            asyncio.run(_refresh_master())
        with session_scope() as session:
            result = seed_watchlists(session, payload)
    except UniverseSourceError as exc:
        raise SystemExit(f"Watchlist seed refused: {exc}") from exc
    print(
        f"Seeded {result.presets} presets / {result.memberships} memberships "
        f"(created {result.created}, updated {result.updated}, deleted {result.deleted})"
    )
    for slug, reason in payload["skipped"].items():
        print(f"  unavailable; retry from live sources later: {slug}: {reason}")


if __name__ == "__main__":
    main()
