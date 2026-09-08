"use client";
import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { ArrowDown, ArrowUp } from "lucide-react";

import { LaneBadge } from "@/components/lane-badge";
import type { SetupOut } from "@/lib/api/types";
import {
  formatNumber,
  formatSessionDate,
  formatSigned,
  formatSignedPercent,
} from "@/lib/format";

export interface MatchRowDetailsProps {
  setup: SetupOut;
  symbol: string;
  comparisonBars: number;
}

/**
 * The raw numbers behind one match, so any row can be audited without
 * re-running the engine: per-lane distance/basis/upper/lower for EMA 10, 20
 * and 50, the EMA 200 and EMA 800 distances that form the long-term trend
 * filter, and the setup candle's OHLC.
 */
export function MatchRowDetails({
  setup,
  symbol,
  comparisonBars,
}: MatchRowDetailsProps) {
  const fastLanes = setup.lanes;

  return (
    <div className="space-y-6 bg-muted/30 p-4">
      <section aria-label={`Fast EMA lanes for ${symbol}`}>
        <h4 className="mb-2 text-sm font-semibold">
          Fast EMA lanes vs their Bollinger Bands
        </h4>
        <p className="mb-2 text-xs text-muted-foreground">
          All values are in percentage points on the same scale as the returns
          below.
        </p>
        <div className="overflow-x-auto">
          <EnterpriseDataTable
            rows={fastLanes}
            columns={[
              {
                id: "lane0",
                header: "Lane",
                sortValue: (lane) => lane.ema,
                cell: (lane) => <>EMA {lane.ema}</>,
              },
              {
                id: "lane1",
                header: "Distance (%)",
                sortValue: (lane) => lane.distance,
                cell: (lane) => <>{formatSigned(lane.distance, 4)}</>,
              },
              {
                id: "lane2",
                header: "Basis (%)",
                sortValue: (lane) => lane.basis,
                cell: (lane) => <>{formatNumber(lane.basis, 4)}</>,
              },
              {
                id: "lane3",
                header: "Upper band (%)",
                sortValue: (lane) => lane.upperBand,
                cell: (lane) => <>{formatNumber(lane.upperBand, 4)}</>,
              },
              {
                id: "lane4",
                header: "Lower band (%)",
                sortValue: (lane) => lane.lowerBand,
                cell: (lane) => <>{formatNumber(lane.lowerBand, 4)}</>,
              },
              {
                id: "lane5",
                header: "Position",
                sortValue: (lane) =>
                  lane.outside ? lane.direction : "Inside band",
                cell: (lane) => (
                  <>
                    {lane.outside ? (
                      <LaneBadge direction={lane.direction} />
                    ) : (
                      <span className="text-sm text-muted-foreground">
                        Inside band
                      </span>
                    )}
                  </>
                ),
              },
            ]}
            getRowId={(lane) => String(lane.ema)}
            label={"Fast EMA lanes for " + symbol}
            searchPlaceholder="Search lane values"
          />
        </div>
      </section>

      <div className="grid gap-6 sm:grid-cols-2">
        <section aria-label={`Long-term trend filter for ${symbol}`}>
          <h4 className="mb-2 text-sm font-semibold">
            Long-term trend filter (EMA 200 / EMA 800)
          </h4>
          <dl className="space-y-1.5 text-sm">
            <SlowEmaPair
              label="EMA 200 distance"
              value={setup.ema200Distance}
            />
            <SlowEmaPair
              label="EMA 800 distance"
              value={setup.ema800Distance}
            />
          </dl>
          <p className="mt-2 text-xs text-muted-foreground">
            Both distances must be <strong>above zero</strong> — the close has
            to sit above the 200-period and the 800-period EMA. A close below
            either slow EMA disqualifies the setup.
          </p>
        </section>

        <section aria-label={`Setup candle OHLC for ${symbol}`}>
          <h4 className="mb-2 text-sm font-semibold">
            Setup candle ({formatSessionDate(setup.date)})
          </h4>
          <dl className="space-y-1.5 text-sm">
            <DetailPair label="Open" value={formatNumber(setup.open)} />
            <DetailPair label="High" value={formatNumber(setup.high)} />
            <DetailPair label="Low" value={formatNumber(setup.low)} />
            <DetailPair label="Close" value={formatNumber(setup.close)} />
            <DetailPair
              label="Bearish (close < open)"
              value={setup.bearish ? "Yes" : "No"}
            />
          </dl>
        </section>
      </div>

      <section aria-label={`Relative strength for ${symbol}`}>
        <h4 className="mb-2 text-sm font-semibold">
          {comparisonBars}-bar comparison vs Nifty 50
        </h4>
        <dl className="space-y-1.5 text-sm">
          <DetailPair
            label="Comparison anchor date"
            value={formatSessionDate(setup.comparisonAnchorDate)}
          />
          <DetailPair
            label="Stock return"
            value={formatSignedPercent(setup.stockReturn)}
          />
          <DetailPair
            label="Nifty 50 return"
            value={formatSignedPercent(setup.niftyReturn)}
          />
          <DetailPair
            label="Alpha (stock − Nifty)"
            value={formatSignedPercent(setup.alpha)}
          />
        </dl>
        <p className="mt-2 text-xs text-muted-foreground">
          Alpha must be above zero for the setup to qualify.
        </p>
      </section>
    </div>
  );
}

/**
 * A slow-EMA distance. The sign carries the meaning — above zero means the
 * close is above that EMA — so it is stated in text and by an icon, never by
 * colour alone.
 */
function SlowEmaPair({ label, value }: { label: string; value: number }) {
  const above = value > 0;
  const Icon = above ? ArrowUp : ArrowDown;

  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="tabular inline-flex items-center gap-1.5 font-medium">
        <Icon aria-hidden="true" className="size-3.5 shrink-0" />
        <span>{formatSignedPercent(value)}</span>
        <span className="sr-only">
          — close is {above ? "above" : "at or below"} this EMA
        </span>
      </dd>
    </div>
  );
}

function DetailPair({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="tabular font-medium">{value}</dd>
    </div>
  );
}
