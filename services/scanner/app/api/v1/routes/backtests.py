"""Historical strategy replay over locally stored candles."""

from fastapi import APIRouter

from app.api.deps import SessionDep, SettingsDep
from app.api.v1.schemas import BacktestOut, BacktestRequest
from app.services.backtest_service import run_backtest

router = APIRouter(prefix="/backtests", tags=["backtests"])


@router.post("", response_model=BacktestOut, summary="Replay a strategy over stored history")
def create_backtest(
    payload: BacktestRequest, session: SessionDep, settings: SettingsDep
) -> BacktestOut:
    return BacktestOut.model_validate(
        run_backtest(
            session,
            watchlist_id=payload.watchlist_id,
            strategy_id=payload.strategy_id,
            start_date=payload.start_date,
            end_date=payload.end_date,
            holding_bars=payload.holding_bars,
            initial_capital=payload.initial_capital,
            settings=settings,
        )
    )
