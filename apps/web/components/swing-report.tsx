import { SwingFactorTable } from "@/components/swing-factor-table";
import { SwingKeyStats } from "@/components/swing-key-stats";
import { SwingRiskFlags } from "@/components/swing-risk-flags";
import { SwingScoreSummary } from "@/components/swing-score-summary";
import { SwingTradePlan } from "@/components/swing-trade-plan";
import type { SwingReport as Report } from "@/lib/api/types";

/**
 * One symbol's complete answer, in the order a decision gets made in:
 * how strong is it, what would the trade be, what could go wrong, what is the
 * evidence, and finally the raw numbers.
 */
export function SwingReportView({ report }: { report: Report }) {
  return (
    <div className="space-y-4">
      <SwingScoreSummary report={report} />
      <SwingTradePlan plan={report.tradePlan} />
      <SwingRiskFlags report={report} />
      <SwingFactorTable report={report} />
      <SwingKeyStats stats={report.keyStats} />
    </div>
  );
}
