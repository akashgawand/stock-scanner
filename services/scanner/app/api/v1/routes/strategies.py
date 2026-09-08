"""Discover the scan strategies available to API clients."""

from fastapi import APIRouter

from app.api.v1.schemas import StrategyListResponse, StrategyOut
from app.scans.strategies import list_strategies

router = APIRouter(prefix="/strategies", tags=["strategies"])


@router.get("", response_model=StrategyListResponse, summary="List scan strategies")
def strategies() -> StrategyListResponse:
    return StrategyListResponse(
        strategies=[
            StrategyOut(
                id=item.id,
                name=item.name,
                description=item.description,
                required_history_bars=item.required_history_bars,
                timeframe=item.timeframe,
                timeframe_selectable=item.timeframe_selectable,
                requires_fundamentals=item.requires_fundamentals,
                supports_csv=item.supports_csv,
            )
            for item in list_strategies()
        ]
    )
