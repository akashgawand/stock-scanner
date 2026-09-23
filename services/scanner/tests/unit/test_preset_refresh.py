from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import pytest
from app.services.market_universe import INDEX_PRESETS, SourceArtifact, UniverseSourceError
from app.services.preset_refresh import (
    PreparedPreset,
    load_batch_snapshot,
    write_batch_snapshot,
)


def test_batch_snapshot_detects_changed_source(tmp_path) -> None:
    artifact = SourceArtifact.create(
        "constituents",
        "https://www.niftyindices.com/IndexConstituent/example.csv",
        b"Symbol,ISIN Code\nACME,INE000A01001\n",
    )
    master = SourceArtifact.create("upstox-active-nse-equity-master", "https://upstox.test", b"[]")
    prepared = (
        PreparedPreset(
            "nse2000",
            "NSE 2000",
            tuple(f"NSE_EQ|{index}" for index in range(2000)),
            (artifact, master),
        ),
    )
    skipped = {item.slug: "unavailable in test" for item in INDEX_PRESETS}
    snapshot = write_batch_snapshot(prepared, tmp_path, skipped=skipped)
    digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()

    assert len(load_batch_snapshot(snapshot, digest)["presets"][0]["instrumentKeys"]) == 2000

    source = next((snapshot.parent / "sources").iterdir())
    source.write_bytes(b"changed")
    with pytest.raises(UniverseSourceError, match="checksum changed"):
        load_batch_snapshot(snapshot, digest)


def test_batch_snapshot_requires_reviewed_manifest_hash(tmp_path) -> None:
    artifact = SourceArtifact.create(
        "upstox-active-nse-equity-master", "https://upstox.test", b"[]"
    )
    prepared = (
        PreparedPreset(
            "nse2000",
            "NSE 2000",
            tuple(f"NSE_EQ|{index}" for index in range(2000)),
            (artifact,),
        ),
    )
    snapshot = write_batch_snapshot(
        prepared,
        tmp_path,
        skipped={item.slug: "unavailable in test" for item in INDEX_PRESETS},
    )

    with pytest.raises(UniverseSourceError, match="reviewed batch"):
        load_batch_snapshot(snapshot, "0" * 64)


def test_source_artifact_records_download_hash() -> None:
    before = datetime.now(UTC)
    artifact = SourceArtifact.create("sample", "https://example.test/sample.csv", b"sample")

    assert artifact.downloaded_at >= before
    assert len(artifact.sha256) == 64
