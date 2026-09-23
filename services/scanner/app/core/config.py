"""Application settings.

Every tunable knob lives here so the scanner's behaviour is auditable from one
place. Strategy defaults reproduce the authoritative Pine indicator definition
and must not be changed without updating docs/PARITY.md.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

IST = ZoneInfo("Asia/Kolkata")

#: Direction a fast average must cross the slow one for a crossover signal.
CrossDirection = Literal["above", "below"]


class ScannerSettings(BaseSettings):
    """Strategy parameters. Defaults are the authoritative values."""

    model_config = SettingsConfigDict(env_prefix="SCANNER_", extra="ignore")

    ema_lengths: tuple[int, ...] = (10, 20, 50, 200, 800)
    fast_ema_lengths: tuple[int, ...] = (10, 20, 50)
    slow_ema_lengths: tuple[int, ...] = (200, 800)

    bb_period: int = 20
    bb_stddev: float = 2.0
    minimum_fast_lanes: int = 2

    comparison_bars: int = 248
    lookback_sessions: int = 3

    require_bearish_candle: bool = True
    require_positive_alpha: bool = True

    # The fast / slow lengths are shared by every crossover strategy: the SMA
    # golden cross and the configurable EMA crossover both read them, because
    # "which two averages are compared" is one decision, not one per strategy.
    # Which *kind* of average is applied to them is the strategy's business.
    golden_cross_fast_ema: int = Field(default=50, ge=2, le=999)
    golden_cross_slow_ema: int = Field(default=200, ge=3, le=1000)

    #: Which way the fast average must cut the slow one to count as a signal.
    ema_crossover_direction: CrossDirection = "above"

    @property
    def crossover_fast_length(self) -> int:
        """Neutral name for the shared fast crossover length."""
        return self.golden_cross_fast_ema

    @property
    def crossover_slow_length(self) -> int:
        """Neutral name for the shared slow crossover length."""
        return self.golden_cross_slow_ema

    #: Weekly rally scanner. ``rally_stage`` narrows the report to one of the
    #: two verdicts; "any" returns both.
    rally_minimum_score: int = Field(default=65, ge=0, le=100)
    rally_stage: Literal["any", "early", "confirmed"] = "any"

    @model_validator(mode="after")
    def _golden_cross_periods_ordered(self) -> ScannerSettings:
        if self.golden_cross_fast_ema >= self.golden_cross_slow_ema:
            raise ValueError("golden_cross_fast_ema must be smaller than golden_cross_slow_ema")
        return self

    @field_validator("bb_period")
    @classmethod
    def _bb_period_positive(cls, v: int) -> int:
        if v < 2:
            raise ValueError("bb_period must be >= 2")
        return v

    @field_validator("bb_stddev")
    @classmethod
    def _bb_stddev_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("bb_stddev must be > 0")
        return v

    @field_validator("comparison_bars")
    @classmethod
    def _comparison_bars_positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("comparison_bars must be >= 1")
        return v


class Settings(BaseSettings):
    """Process-wide configuration, sourced from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Core -------------------------------------------------------------
    app_name: str = "Purple Setup Scanner"
    environment: str = "development"
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"

    # --- Database ---------------------------------------------------------
    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/purple_scanner"
    )

    # --- Upstox -----------------------------------------------------------
    upstox_client_id: str = ""
    upstox_client_secret: str = ""
    upstox_redirect_uri: str = "http://localhost:8000/api/v1/auth/upstox/callback"
    upstox_api_base: str = "https://api.upstox.com"
    upstox_auth_base: str = "https://api.upstox.com/v2/login/authorization/dialog"
    upstox_instruments_url: str = (
        "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
    )

    # --- Security ---------------------------------------------------------
    token_encryption_key: str = ""
    web_origin: str = "http://localhost:3000"
    oauth_state_ttl_seconds: int = 600

    # --- HTTP client ------------------------------------------------------
    http_timeout_seconds: float = 30.0
    http_connect_timeout_seconds: float = 10.0
    http_max_retries: int = 4
    http_backoff_base_seconds: float = 0.5
    http_backoff_max_seconds: float = 20.0
    provider_max_concurrency: int = 6
    upstox_historical_requests_per_minute: int = 55
    fundamental_cache_ttl_hours: int = 168

    # --- Sync -------------------------------------------------------------
    backfill_years: int = 6
    candle_chunk_days: int = 3650

    # --- Market calendar --------------------------------------------------
    market_close_finalization_hhmm: str = "16:00"
    benchmark_symbol: str = "NIFTY 50"
    benchmark_instrument_key: str = "NSE_INDEX|Nifty 50"

    # --- Scheduling -------------------------------------------------------
    schedule_enabled: bool = False
    schedule_hhmm: str = "16:30"
    scan_stale_timeout_minutes: int = 60
    sync_stale_timeout_minutes: int = 10

    # --- Limits -----------------------------------------------------------
    csv_max_bytes: int = 25 * 1024 * 1024
    csv_max_rows: int = 2_000_000
    max_symbols_per_watchlist: int = 5000
    rate_limit_scan_per_minute: int = 6
    rate_limit_sync_per_minute: int = 6
    rate_limit_auth_per_minute: int = 20

    scanner: ScannerSettings = Field(default_factory=ScannerSettings)

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}

    @property
    def market_close_time(self) -> tuple[int, int]:
        hh, mm = self.market_close_finalization_hhmm.split(":")
        return int(hh), int(mm)

    @property
    def schedule_time(self) -> tuple[int, int]:
        hh, mm = self.schedule_hhmm.split(":")
        return int(hh), int(mm)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Test helper — drop the cached Settings instance."""
    get_settings.cache_clear()
