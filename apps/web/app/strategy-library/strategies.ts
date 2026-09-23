export type StrategyVisual =
  | "purple"
  | "cross"
  | "pullback"
  | "compression"
  | "breakout"
  | "trendline"
  | "confluence"
  | "rally";

export interface StrategyGuide {
  id: string;
  name: string;
  category: "Daily" | "Weekly" | "Multi-timeframe" | "Fundamental";
  timeframe: string;
  history: string;
  summary: string;
  data: string;
  trigger: string;
  risk: string;
  limitation: string;
  visual: StrategyVisual;
}

export const STRATEGY_GUIDES: readonly StrategyGuide[] = [
  {
    id: "purple_setup",
    name: "Purple setup",
    category: "Daily",
    timeframe: "Daily",
    history: "800 bars + Nifty 50",
    summary:
      "A bearish pullback stretched from fast averages while the long trend and benchmark edge remain positive.",
    data: "Completed daily OHLCV, EMA 10/20/50/200/800 and aligned Nifty 50 closes.",
    trigger:
      "A bearish candle closes above EMA 200 and EMA 800; at least two fast-EMA distance lanes sit outside their Bollinger bands; 248-bar stock return beats Nifty 50.",
    risk: "Detection only. The scanner does not define entry, stop, target or position size for this setup.",
    limitation:
      "Outside lanes may point in different directions. It is a pullback context, not a reversal confirmation, and the current intraday candle is excluded.",
    visual: "purple",
  },
  {
    id: "ema_golden_cross",
    name: "SMA golden cross",
    category: "Daily",
    timeframe: "Daily",
    history: "201 closes",
    summary:
      "A fresh bullish cross of the configured fast simple moving average over the slow average.",
    data: "Completed daily closes; defaults are SMA 50 and SMA 200.",
    trigger:
      "Fast SMA is above slow SMA on the signal session and was at or below it on the previous stock session.",
    risk: "Event detection only. No entry price, protective stop or profit-taking rule is generated.",
    limitation:
      "Moving averages lag and can whipsaw in a range. Volume, market regime and trade quality are not filters.",
    visual: "cross",
  },
  {
    id: "daily_ema_pullback",
    name: "Daily EMA pullback",
    category: "Daily",
    timeframe: "Daily",
    history: "201 OHLC bars",
    summary:
      "A trend-continuation entry after price tests EMA 50 and reclaims it with positive momentum.",
    data: "Completed daily OHLC, EMA 50/200, Wilder RSI 14 and ATR 14.",
    trigger:
      "EMA 50 is above EMA 200, the candle trades at or below EMA 50, closes back above it, and RSI 14 is above 50.",
    risk: "Enter at the next session open; stop one ATR below entry; target two ATR above entry; exit early on a daily close below EMA 50.",
    limitation:
      "A latest-session match has no executable price until the next open arrives, and gaps can materially change the planned risk.",
    visual: "pullback",
  },
  {
    id: "about_to_breakout",
    name: "About to Breakout",
    category: "Daily",
    timeframe: "Daily",
    history: "201 OHLCV bars",
    summary:
      "A watch-stage scan for an orderly uptrend compressing directly beneath recent resistance.",
    data: "Completed daily OHLCV, EMA 50/200, RSI 14, ATR 14 and 20-session resistance.",
    trigger:
      "Close is above EMA 50 above EMA 200, within 15% of EMA 50 and 95-100% of the prior 20-session high; volume is above average, RSI is 50-68 and ATR is contracting.",
    risk: "Watchlist signal only. Entry, stop and target wait for a separate breakout or execution rule.",
    limitation:
      "Price can remain under resistance or fail there. The scan is technical only; point-in-time fundamentals are not applied.",
    visual: "compression",
  },
  {
    id: "breakout_confirmed",
    name: "Breakout Confirmed",
    category: "Daily",
    timeframe: "Daily",
    history: "201 OHLCV bars",
    summary:
      "A fresh 20-session closing high supported by trend, momentum and expanded participation.",
    data: "Completed daily OHLCV, EMA 50/200, RSI 14, ATR 14 and prior 20-session highs and volume.",
    trigger:
      "Close clears the prior 20-session high, volume exceeds 1.5x its 20-session average, RSI is 50-70, and the established EMA trend is no more than 15% extended.",
    risk: "Enter at the next session open; stop one ATR below the signal low; target two times the resulting entry risk.",
    limitation:
      "The next-open gap changes both risk and target. Fundamental quality and overhead resistance beyond the 20-session window are not checked.",
    visual: "breakout",
  },
  {
    id: "weekly_trendline_breakout",
    name: "Weekly Trendline Breakout",
    category: "Weekly",
    timeframe: "Weekly",
    history: "30-104 weeks",
    summary:
      "The first completed weekly close above a validated, descending three-touch resistance line.",
    data: "Completed weekly OHLC with pivot highs separated by at least three weeks.",
    trigger:
      "At least three pivots sit within 1.5% of one falling line; the prior close is at or below it and the latest close is above it.",
    risk: "Enter at the following week open when available; place the stop at the breakout-week low; no take-profit rule is assumed.",
    limitation:
      "Line fitting is sensitive to pivot geometry. A forming week is never a signal, and the strategy supplies no volume confirmation or target.",
    visual: "trendline",
  },
  {
    id: "swing_confluence",
    name: "Swing Confluence",
    category: "Multi-timeframe",
    timeframe: "Daily + weekly",
    history: "252 days + 54 weeks",
    summary:
      "A fresh daily breakout or EMA 50 pullback allowed only when weekly trend and trade quality agree.",
    data: "Completed daily and weekly OHLCV, trend averages, RSI 14, ATR 14, turnover and weekly structure.",
    trigger:
      "Weekly price and EMA structure must be bullish and Stage 2; a fresh daily setup must pass volume, momentum and extension gates, with at least four of five framework checks agreeing.",
    risk: "A structural stop is capped at 8% and emitted targets must offer at least 1.8 units of reward per unit of risk.",
    limitation:
      "Mandatory gates cannot be rescued by a high score. Fundamentals are absent, so confluence describes technical agreement rather than business quality.",
    visual: "confluence",
  },
  {
    id: "minervini_vcp",
    name: "Minervini VCP confluence",
    category: "Multi-timeframe",
    timeframe: "Daily + weekly + fundamentals",
    history: "252 days + 54 weeks",
    summary:
      "Technical VCP confluence admitted only when company growth and institutional sponsorship also pass.",
    data: "Stored daily and weekly OHLCV plus live Upstox quarterly income and shareholding history.",
    trigger:
      "The Swing Confluence trigger must pass first; latest revenue and net-profit growth must be positive, and combined FII, DII and mutual-fund ownership cannot decline.",
    risk: "Uses the same structural stop, 8% cap and minimum 1.8 reward/risk gate as Swing Confluence.",
    limitation:
      "Fundamentals are a current scan-time snapshot, not point-in-time historical data for backtesting.",
    visual: "confluence",
  },
  {
    id: "j_law_confluence",
    name: "J Law fundamental confluence",
    category: "Multi-timeframe",
    timeframe: "Daily + weekly + fundamentals",
    history: "252 days + 54 weeks",
    summary:
      "Technical context and trade quality admitted only when current growth and sector-relative returns pass.",
    data: "Stored daily and weekly OHLCV plus live Upstox quarterly income, ROE, ROCE and sector values.",
    trigger:
      "The Swing Confluence trigger must pass first; growth must be positive and company ROE and ROCE must meet or exceed sector values.",
    risk: "Uses the same structural stop, 8% cap and minimum 1.8 reward/risk gate as Swing Confluence.",
    limitation:
      "Sector rotation and news catalysts remain outside the model, and fundamentals are current rather than historical snapshots.",
    visual: "confluence",
  },
  {
    id: "ema_crossover",
    name: "EMA crossover",
    category: "Multi-timeframe",
    timeframe: "Daily or weekly",
    history: "201 closes",
    summary:
      "A configurable fast exponential average crossing a slow one in either direction and timeframe.",
    data: "Completed daily or weekly closes; defaults are TradingView-style EMA 50 and EMA 200.",
    trigger:
      "For an upward cross, fast EMA moves from at-or-below to strictly above slow EMA; the inverse rule detects downward crosses.",
    risk: "Event detection only. The result reports the cross and separation, not a stop, target or sizing plan.",
    limitation:
      "A crossover is an event, not proof of a durable trend. It has no volume, volatility, market-regime or risk/reward filter.",
    visual: "cross",
  },
  {
    id: "ema_cluster_cross",
    name: "EMA 20/50 cluster cross",
    category: "Daily",
    timeframe: "Daily",
    history: "201 OHLCV bars",
    summary:
      "EMA 20 and EMA 50 crossing above EMA 200 close together, retained as a recent watchlist.",
    data: "Completed daily OHLCV with TradingView-style EMA 20, EMA 50 and EMA 200.",
    trigger:
      "Both bullish crosses occur within seven stock sessions and both dates remain inside the latest ten completed market sessions.",
    risk: "Shows the nearest prior 60-session overhead high and crossover-volume changes; no entry, stop, target or sizing rule is generated.",
    limitation:
      "Moving-average crosses lag price. Resistance is a simple historical overhead-high reference, and volume is evidence rather than a qualification filter.",
    visual: "cross",
  },
  {
    id: "weekly_rally_setup",
    name: "Weekly rally setup",
    category: "Weekly",
    timeframe: "Weekly",
    history: "60 weeks + benchmark",
    summary:
      "A scored Stage 2 base with tightening range, drying volume and relative strength, reported before and after breakout.",
    data: "Completed weekly OHLCV, EMA 10/20/50, ATR 20, RSI 14, turnover and aligned benchmark closes.",
    trigger:
      "An 8-30 week base must pass trend, liquidity, RSI 55-75 and 12-week relative-strength gates. Early setups sit within 3% of resistance; confirmed breaks require at least 1.8x volume.",
    risk: "Plan at the completed close; stop below a recent pivot by 0.1 ATR, capped at 12%; take 50% at 2R and trail the rest below weekly EMA 10.",
    limitation:
      "The score never overrides a failed gate, early setups are not confirmed trades, and weekly signals react more slowly than daily price action.",
    visual: "rally",
  },
  {
    id: "relative_strength_breakout",
    name: "Relative-strength breakout",
    category: "Daily",
    timeframe: "Daily",
    history: "200 aligned sessions; at least 5 eligible equities",
    summary:
      "Six-month leaders breaking out on volume in a rising market, with an explicit paper trade lifecycle.",
    data: "Nifty 50 and selected NSE EQ company shares; use the Nifty 500 preset. Daily turnover is estimated as close × volume.",
    trigger:
      "Nifty > SMA 200; stock close > SMA 50 > SMA 200; top 20% by 126-session excess return; close above prior 20 highs; volume at least 1.5× prior 20 average; previous average daily turnover above ₹10 crore.",
    risk: "Next open above breakout and no more than close + 0.5 ATR; stop signal low − 0.25 ATR, maximum distance 6%. Sell half at 2R, then trail highest completed close − 2 ATR. Exit next open after 20 holding sessions. Risk 0.5%, position cap 20%, combined open risk 2%.",
    limitation:
      "Unproven strategy. Independent gross paper replays use conservative daily-bar fills, not a portfolio backtest. Current watchlist membership is not historical index membership. Size against user-supplied open risk and costs.",
    visual: "breakout",
  },
  {
    id: "momentum_leaders",
    name: "Momentum leaders (1–2 months)",
    category: "Daily",
    timeframe: "Daily",
    history: "253 aligned sessions; at least 5 eligible equities",
    summary:
      "Liquid top-20% market leaders making higher highs and higher lows near their 52-week high.",
    data: "Completed daily OHLCV for selected NSE EQ company shares plus aligned Nifty 50 candles; use the Nifty 500 preset.",
    trigger:
      "Nifty above SMA 200; stock above ordered SMA 20/50/200; positive 1/3/6-month returns; 3/6-month outperformance; rising 20-session structure; within 5% of the prior 52-week high; no more than 2.5 ATR above SMA 20 and RSI at most 85.",
    risk: "Latest close is a planning reference. Stop at the 10-session low with at most 8% price risk; 2R is a reference target and 20–40 sessions is the review window.",
    limitation:
      "A ranking and chart filter cannot predict profit. Results need slippage, costs, corporate-action checks and out-of-sample portfolio backtesting before live use.",
    visual: "rally",
  },
  {
    id: "alpha_momentum_compounder",
    name: "Alpha Momentum Compounder — AMC 100",
    category: "Daily",
    timeframe: "Daily",
    history:
      "253 aligned selected-universe sessions + current Upstox income history",
    summary:
      "Earnings-supported leaders ranked out of 100 after a confirmed breakout or EMA 10/20 reclaim.",
    data: "Selected watchlist and seeded industry memberships, completed daily OHLCV, Nifty 50 and current Upstox revenue and net-profit history.",
    trigger:
      "Price and liquidity gates, positive 3/6-month excess return, a contracted 3–10 day breakout or low-volume EMA 10/20 pullback, and revenue growth of 20% or profit growth of 25%.",
    risk: "Latest close is the planning entry; stop sits 0.1 ATR below setup structure with at most 7% risk and at least 1.8R expected reward. Only scores of 80+ appear.",
    limitation:
      "Upstox does not provide an earnings announcement timestamp here, so this is an earnings-supported current setup rather than a verified post-announcement drift signal. Positions and exits are not persisted.",
    visual: "confluence",
  },
  {
    id: "fundamental_growth",
    name: "Fundamental Growth Rank",
    category: "Fundamental",
    timeframe: "Current snapshot",
    history: "Latest Upstox income statement and key-ratio sector benchmarks",
    summary:
      "A fundamentals-only ranking for companies with growing revenue and profit, positive returns on capital and reasonable relative valuation.",
    data: "Current revenue and net-profit growth plus company and sector P/E, P/B, ROA, ROE, ROCE and EV/EBITDA from Upstox.",
    trigger:
      "Both revenue and net profit must grow; ROA, ROE and ROCE must be positive; the combined growth, quality and valuation score must reach 60/100.",
    risk: "No entry, stop or target is produced because price and charts are intentionally excluded. Use the result as a research shortlist, not a trade signal.",
    limitation:
      "Inputs are current snapshots rather than point-in-time history. Debt, cash flow, margins, governance and future earnings are not available in the present provider payload, and the score cannot predict returns.",
    visual: "confluence",
  },
  {
    id: "gap_up_momentum",
    name: "Gap-up open",
    category: "Daily",
    timeframe: "Daily",
    history: "2 completed stock sessions",
    summary: "Stocks that opened above their previous close.",
    data: "The latest two completed daily candles for each selected NSE equity.",
    trigger: "Latest open is strictly greater than the previous close.",
    risk: "No risk, liquidity, volume, trend or gap-hold filter is applied.",
    limitation:
      "A positive opening gap alone does not imply continuation or profitability.",
    visual: "rally",
  },
] as const;
