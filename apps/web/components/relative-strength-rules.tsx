export function RelativeStrengthRules() {
  return (
    <div className="space-y-2 text-sm text-muted-foreground">
      <p>
        Use the Nifty 500 preset watchlist. Ranking covers eligible members of
        the selected watchlist, with at least five eligible stocks; index
        membership is not automatically verified. Active NSE EQ company shares
        only. Previous 20-session average close × volume must exceed ₹10 crore
        per day.
      </p>
      <p>
        Nifty 50 close above SMA 200; stock close above SMA 50 above SMA 200.
        Top 20% by 126-session return minus Nifty return. Close above the
        previous 20-session high with volume at least 1.5× the previous
        20-session average.
      </p>
      <p>
        Enter only at the next session opening execution above the breakout
        level, at most signal close + 0.5 ATR 14, and within 6% of the stop.
        Stop: signal low − 0.25 ATR. Skip an invalid opening price; the
        opportunity then expires.
      </p>
      <p>
        At entry + 2R sell half, rounded down (exit fully for one share). Keep
        the original stop for the rest of that session. After taking partial
        profit, update the stop each evening to the higher of the previous stop
        and highest completed close since entry − 2 ATR. It takes effect next
        session. Exit the remainder at the next open after 20 completed holding
        sessions.
      </p>
      <p>
        Paper defaults: 0.5% account risk per trade, 20% capital per position
        and 2% combined open risk. Enter existing open risk yourself. Gap losses
        can exceed planned risk. Performance and superiority over other
        strategies have not been established.
      </p>
    </div>
  );
}
