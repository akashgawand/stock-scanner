"use client";
import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { SwingFactorVerdict, SwingReport } from "@/lib/api/types";

const VERDICT_BADGE: Record<
  SwingFactorVerdict,
  { variant: "success" | "info" | "warning" | "neutral"; label: string }
> = {
  STRONG: { variant: "success", label: "Strong" },
  OK: { variant: "info", label: "OK" },
  WEAK: { variant: "warning", label: "Weak" },
  UNAVAILABLE: { variant: "neutral", label: "No data" },
};

/**
 * Every measured factor, grouped by pillar, with what it earned and why.
 *
 * This is the audit trail. A score is only useful to argue with if the reader
 * can see the twenty-odd numbers behind it, including the ones that could not
 * be measured — which is why unavailable rows are shown rather than hidden.
 */
export function SwingFactorTable({ report }: { report: SwingReport }) {
  return (
    <Card>
      <CardHeader className="border-b border-border/70 pb-4">
        <CardTitle>Factor evidence</CardTitle>
        <CardDescription>
          Every input to the score, with the points it earned out of its budget.
          Rows marked &ldquo;no data&rdquo; were dropped from the total rather
          than counted as zero.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        <EnterpriseDataTable
          rows={report.pillars.flatMap((pillar) =>
            pillar.factors.map((factor) => ({
              ...factor,
              pillarLabel: pillar.label,
              pillarDescription: pillar.description,
              pillarPoints: pillar.available
                ? pillar.points.toFixed(1) + " / " + pillar.maxPoints
                : "—",
            })),
          )}
          columns={[
            {
              id: "pillar",
              header: "Pillar",
              sortValue: (factor) => factor.pillarLabel,
              cell: (factor) => (
                <div>
                  <strong>{factor.pillarLabel}</strong>
                  <p className="text-xs text-muted-foreground">
                    {factor.pillarDescription}
                  </p>
                  <p>{factor.pillarPoints}</p>
                </div>
              ),
            },
            {
              id: "factor0",
              header: "Factor",
              sortValue: (factor) => factor.label,
              cell: (factor) => <>{factor.label}</>,
            },
            {
              id: "factor1",
              header: "Value",
              sortValue: (factor) => factor.value,
              searchValue: (factor) => factor.display,
              cell: (factor) => <>{factor.display}</>,
            },
            {
              id: "factor2",
              header: "Points",
              sortValue: (factor) => (factor.available ? factor.points : null),
              cell: (factor) => (
                <>
                  {factor.available
                    ? `${trim(factor.points)} / ${trim(factor.maxPoints)}`
                    : `— / ${trim(factor.maxPoints)}`}
                </>
              ),
            },
            {
              id: "factor3",
              header: "Reading",
              sortValue: (factor) => VERDICT_BADGE[factor.verdict].label,
              cell: (factor) => (
                <>
                  <Badge variant={VERDICT_BADGE[factor.verdict].variant}>
                    {VERDICT_BADGE[factor.verdict].label}
                  </Badge>
                </>
              ),
            },
            {
              id: "factor4",
              header: "What it means",
              sortValue: (factor) => factor.note,
              cell: (factor) => <>{factor.note}</>,
            },
          ]}
          getRowId={(factor) => factor.pillar + "-" + factor.key}
          label="Factor evidence"
          searchPlaceholder="Search factor evidence"
        />
      </CardContent>
    </Card>
  );
}

/** `4` rather than `4.0`, but `2.5` stays `2.5`. */
function trim(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}
