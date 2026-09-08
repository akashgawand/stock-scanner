"""CSV upload scanning - the path that needs no Upstox connection at all."""

from __future__ import annotations

import pytest
from app.core.config import reset_settings_cache
from fastapi.testclient import TestClient

from tests.api.conftest import (
    BENCHMARK_SYMBOL,
    benchmark_series,
    candles_csv,
    matching_stock,
    quiet_stock,
    trading_dates,
)

FULL_HISTORY = 1100


def _upload(
    client: TestClient,
    payload: bytes,
    *,
    filename: str = "candles.csv",
    benchmark: str = BENCHMARK_SYMBOL,
    **extra: str,
):
    return client.post(
        "/api/v1/scans/csv",
        files={"file": (filename, payload, "text/csv")},
        data={"benchmarkSymbol": benchmark, **extra},
    )


def test_a_valid_upload_scans_with_the_same_engine(client: TestClient) -> None:
    dates = trading_dates(FULL_HISTORY)
    payload = candles_csv(
        {
            "ACME": matching_stock(dates),
            "BETA": quiet_stock(dates),
            BENCHMARK_SYMBOL: benchmark_series(dates),
        }
    )

    response = _upload(client, payload)

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "CSV"
    assert body["status"] == "COMPLETED"
    assert body["asOfSession"] == dates[-1].isoformat()
    assert [match["symbol"] for match in body["matches"]] == ["ACME"]
    assert body["summary"] == {"requested": 2, "scanned": 2, "matched": 1, "invalid": 0}
    setup = body["matches"][0]["setups"][0]
    assert setup["date"] == dates[-1].isoformat()
    assert setup["ema800Distance"] > 0
    assert setup["alpha"] > 0

    stored = client.get(f"/api/v1/scans/{body['id']}").json()
    assert stored["matches"] == body["matches"]


def test_the_uploaded_benchmark_must_be_present(client: TestClient) -> None:
    dates = trading_dates(40)
    payload = candles_csv({"ACME": quiet_stock(dates)})

    response = _upload(client, payload)

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "CSV_INVALID"
    assert "NIFTY 50" in body["error"]["message"]


def test_a_missing_column_is_named(client: TestClient) -> None:
    payload = b"date,symbol,open,high,low,close\n2025-01-01,ACME,1,2,0.5,1.5\n"

    response = _upload(client, payload)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CSV_INVALID"
    assert "volume" in response.json()["error"]["message"]


def test_a_duplicate_row_is_rejected(client: TestClient) -> None:
    payload = (
        b"date,symbol,open,high,low,close,volume\n"
        b"2025-01-02,ACME,10,11,9,10.5,100\n"
        b"2025-01-02,ACME,10,11,9,10.5,100\n"
    )

    response = _upload(client, payload)

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "CSV_INVALID"
    assert "duplicate" in body["error"]["message"].lower()


def test_a_non_numeric_price_is_rejected(client: TestClient) -> None:
    payload = b"date,symbol,open,high,low,close,volume\n2025-01-02,ACME,ten,11,9,10.5,100\n"

    response = _upload(client, payload)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CSV_INVALID"
    assert "not a number" in response.json()["error"]["message"]


def test_a_zero_price_is_rejected(client: TestClient) -> None:
    payload = b"date,symbol,open,high,low,close,volume\n2025-01-02,ACME,0,11,9,10.5,100\n"

    response = _upload(client, payload)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CSV_INVALID"
    assert "greater than zero" in response.json()["error"]["message"]


def test_a_non_csv_filename_is_rejected(client: TestClient) -> None:
    payload = b"date,symbol,open,high,low,close,volume\n2025-01-02,ACME,10,11,9,10.5,100\n"

    response = _upload(client, payload, filename="prices.xlsx")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CSV_INVALID"


def test_an_empty_upload_is_rejected(client: TestClient) -> None:
    response = _upload(client, b"")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CSV_INVALID"


def test_fundamental_playbooks_are_rejected_for_csv(client: TestClient) -> None:
    response = _upload(client, b"ignored", strategyId="minervini_vcp")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CSV_INVALID"
    assert "live Upstox fundamentals" in response.json()["error"]["message"]


def test_an_oversized_upload_is_refused_before_parsing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CSV_MAX_BYTES", "128")
    reset_settings_cache()
    dates = trading_dates(40)
    payload = candles_csv({"ACME": quiet_stock(dates)})

    response = _upload(client, payload)

    assert response.status_code == 413
    body = response.json()
    assert body["error"]["code"] == "CSV_TOO_LARGE"
    assert body["error"]["details"]["maxBytes"] == 128


def test_too_many_rows_is_refused(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CSV_MAX_ROWS", "5")
    reset_settings_cache()
    dates = trading_dates(40)
    payload = candles_csv({"ACME": quiet_stock(dates)})

    response = _upload(client, payload)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "CSV_TOO_LARGE"


def test_the_filename_is_sanitised_and_never_used_as_a_path(client: TestClient) -> None:
    dates = trading_dates(40)
    payload = candles_csv({"ACME": quiet_stock(dates), BENCHMARK_SYMBOL: benchmark_series(dates)})

    response = _upload(client, payload, filename="../../etc/passwd.csv")

    # The traversal is stripped, so the upload is simply parsed and scanned.
    assert response.status_code == 200
    assert response.json()["source"] == "CSV"


def test_csv_scan_settings_can_be_overridden(client: TestClient) -> None:
    dates = trading_dates(FULL_HISTORY)
    payload = candles_csv(
        {"ACME": matching_stock(dates), BENCHMARK_SYMBOL: benchmark_series(dates)}
    )

    body = _upload(client, payload, lookbackSessions="1", minimumFastLanes="3").json()

    assert body["settings"]["lookbackSessions"] == 1
    assert body["settings"]["minimumFastLanes"] == 3
    assert len(body["sessionsChecked"]) == 1
