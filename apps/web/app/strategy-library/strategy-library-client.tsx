"use client";

import { useEffect, useRef } from "react";

import Link from "next/link";

import gsap from "gsap";
import { AlertTriangle, Database, ShieldCheck, Target } from "lucide-react";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { MetricStrip } from "@/components/metric-strip";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

import {
  STRATEGY_GUIDES,
  type StrategyGuide,
  type StrategyVisual,
} from "./strategies";

const categories = ["Daily", "Weekly", "Multi-timeframe"] as const;

const STRATEGY_COLUMNS: readonly EnterpriseColumn<StrategyGuide>[] = [
  {
    id: "strategy",
    header: "Strategy",
    cell: (strategy) => (
      <div className="min-w-64">
        <p className="font-semibold text-foreground">{strategy.name}</p>
        <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">
          {strategy.summary}
        </p>
      </div>
    ),
    sortValue: (strategy) => strategy.name,
    searchValue: (strategy) =>
      `${strategy.name} ${strategy.summary} ${strategy.trigger}`,
    hideable: false,
  },
  {
    id: "category",
    header: "Category",
    cell: (strategy) => <Badge variant="neutral">{strategy.category}</Badge>,
    sortValue: (strategy) => strategy.category,
    searchValue: (strategy) => strategy.category,
  },
  {
    id: "timeframe",
    header: "Timeframe",
    cell: (strategy) => strategy.timeframe,
    sortValue: (strategy) => strategy.timeframe,
    searchValue: (strategy) => strategy.timeframe,
  },
  {
    id: "history",
    header: "Minimum history",
    cell: (strategy) => (
      <span className="whitespace-nowrap text-muted-foreground">
        {strategy.history}
      </span>
    ),
    sortValue: (strategy) => strategy.history,
    searchValue: (strategy) => strategy.history,
  },
  {
    id: "action",
    header: "Action",
    cell: (strategy) => (
      <Button asChild variant="outline" size="sm">
        <Link href={strategyRunnerRoute(strategy.id)}>Open workspace</Link>
      </Button>
    ),
    hideable: false,
  },
];

export function StrategyLibraryClient() {
  const scope = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const root = scope.current;
    if (!root) return;

    const sections = Array.from(
      root.querySelectorAll<HTMLElement>("[data-strategy]"),
    );
    const paths = Array.from(
      root.querySelectorAll<SVGPathElement>("[data-draw]"),
    );
    const reducedMotion = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    let observer: IntersectionObserver | undefined;

    const context = gsap.context(() => {
      if (reducedMotion) {
        return;
      }

      gsap.from("[data-intro]", {
        opacity: 0,
        y: 18,
        duration: 0.55,
        stagger: 0.08,
        ease: "power2.out",
      });
      gsap.set(sections, { opacity: 0, y: 28 });
      gsap.set(paths, { strokeDasharray: 180, strokeDashoffset: 180 });

      observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            const section = entry.target as HTMLElement;
            gsap.to(section, {
              opacity: 1,
              y: 0,
              duration: 0.55,
              ease: "power2.out",
            });
            gsap.to(section.querySelectorAll("[data-draw]"), {
              strokeDashoffset: 0,
              duration: 0.85,
              stagger: 0.08,
              ease: "power2.inOut",
            });
            observer?.unobserve(section);
          }
        },
        { rootMargin: "0px 0px -12% 0px", threshold: 0.12 },
      );

      sections.forEach((section) => observer?.observe(section));
    }, root);

    return () => {
      observer?.disconnect();
      gsap.killTweensOf([...sections, ...paths]);
      context.revert();
    };
  }, []);

  return (
    <div ref={scope} className="workspace">
      <div data-intro>
        <PageHeader
          title="Strategy library"
          description="Review the data, trigger, risk model and limitations for every scanner strategy."
          actions={<Badge variant="outline">11 registered strategies</Badge>}
        />
      </div>

      <div data-intro>
        <MetricStrip
          items={[
            {
              label: "Catalog",
              value: "11 strategies",
              detail: "All active scan engines",
            },
            {
              label: "Daily",
              value: "6 strategies",
              detail: "Completed NSE sessions",
            },
            {
              label: "Weekly",
              value: "2 strategies",
              detail: "Completed NSE weeks",
            },
            {
              label: "Multi-timeframe",
              value: "3 strategies",
              detail: "Daily + weekly confluence",
            },
          ]}
        />
      </div>

      <div
        data-intro
        className="border-l-2 border-warning bg-warning/5 px-4 py-3 text-sm"
      >
        <span className="font-semibold">Decision support only.</span>{" "}
        <span className="text-muted-foreground">
          Matches do not place orders; stops can gap and sizing remains an
          operator decision.
        </span>
      </div>

      <div data-intro>
        <EnterpriseDataTable
          rows={STRATEGY_GUIDES}
          columns={STRATEGY_COLUMNS}
          getRowId={(strategy) => strategy.id}
          label="Strategy comparison"
          searchPlaceholder="Search strategy, trigger or timeframe"
          pageSize={9}
          emptyTitle="No strategies match"
          emptyDescription="Clear the search to restore the complete strategy catalog."
        />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <aside className="lg:sticky lg:top-24">
          <nav aria-label="Strategy index" className="space-y-6">
            {categories.map((category) => (
              <div key={category}>
                <p className="mb-2 text-[0.6875rem] font-semibold uppercase text-muted-foreground">
                  {category}
                </p>
                <ul className="space-y-1 border-l border-border">
                  {STRATEGY_GUIDES.filter(
                    (strategy) => strategy.category === category,
                  ).map((strategy) => (
                    <li key={strategy.id}>
                      <a
                        href={`#${strategy.id}`}
                        className="block border-l border-transparent py-1.5 pl-3 text-sm text-muted-foreground transition-colors hover:border-primary hover:text-foreground"
                      >
                        {strategy.name}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
        </aside>

        <div className="grid min-w-0 gap-x-5 xl:grid-cols-2">
          {STRATEGY_GUIDES.map((strategy, index) => (
            <article
              id={strategy.id}
              key={strategy.id}
              data-strategy
              className="scroll-mt-24 border-b border-border py-5 first:pt-0"
            >
              <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_8rem]">
                <div>
                  <div className="flex flex-wrap items-baseline justify-between gap-3">
                    <div className="flex items-baseline gap-3">
                      <span className="tabular text-xs font-semibold text-primary">
                        {String(index + 1).padStart(2, "0")}
                      </span>
                      <h2 className="text-base font-semibold">
                        {strategy.name}
                      </h2>
                    </div>
                    <div className="flex gap-2 text-xs text-muted-foreground">
                      <span>{strategy.timeframe}</span>
                      <span aria-hidden="true">/</span>
                      <span>{strategy.history}</span>
                    </div>
                  </div>

                  <p className="mt-2 max-w-3xl text-sm leading-5 text-muted-foreground">
                    {strategy.summary}
                  </p>

                  <dl className="mt-4 grid gap-x-5 gap-y-4">
                    <Definition
                      icon={<Database aria-hidden="true" />}
                      label="Data required"
                      value={strategy.data}
                    />
                    <Definition
                      icon={<Target aria-hidden="true" />}
                      label="Match logic"
                      value={strategy.trigger}
                    />
                    <Definition
                      icon={<ShieldCheck aria-hidden="true" />}
                      label="Entry and risk"
                      value={strategy.risk}
                    />
                    <Definition
                      icon={<AlertTriangle aria-hidden="true" />}
                      label="Know the limit"
                      value={strategy.limitation}
                    />
                  </dl>
                  <Button asChild variant="outline" size="sm" className="mt-4">
                    <Link href={strategyRunnerRoute(strategy.id)}>
                      Open execution workspace
                    </Link>
                  </Button>
                </div>

                <div className="order-first sm:order-none">
                  <StrategyIllustration
                    visual={strategy.visual}
                    label={`${strategy.name} pattern illustration`}
                  />
                </div>
              </div>
            </article>
          ))}
        </div>
      </div>
    </div>
  );
}

function strategyRunnerRoute(strategyId: string): string {
  if (strategyId === "ema_crossover") return "/ema-crossover";
  if (strategyId === "weekly_rally_setup") return "/rally";
  if (
    strategyId === "alpha_momentum_compounder" ||
    strategyId === "daily_ema_pullback" ||
    strategyId === "swing_confluence" ||
    strategyId === "minervini_vcp" ||
    strategyId === "j_law_confluence"
  ) {
    return "/champion-lab";
  }
  return "/";
}

function Definition({
  icon,
  label,
  value,
}: {
  icon: React.ReactElement<{ className?: string }>;
  label: string;
  value: string;
}) {
  return (
    <div className="border-t border-border/80 pt-3">
      <dt className="flex items-center gap-2 text-xs font-semibold uppercase text-foreground">
        <span className="text-primary [&>svg]:size-3.5">{icon}</span>
        {label}
      </dt>
      <dd className="mt-1.5 text-sm leading-5 text-muted-foreground">
        {value}
      </dd>
    </div>
  );
}

function StrategyIllustration({
  visual,
  label,
}: {
  visual: StrategyVisual;
  label: string;
}) {
  const pricePaths: Record<StrategyVisual, string> = {
    purple:
      "M12 74 C32 70 44 49 64 45 C82 41 91 26 108 23 C125 20 133 52 148 58 C166 65 177 49 188 41",
    cross:
      "M12 68 C42 66 54 62 75 53 C98 43 113 34 137 28 C154 24 173 23 188 22",
    pullback:
      "M12 69 C35 61 52 42 70 31 C87 20 101 27 111 45 C122 63 139 55 151 39 C165 22 179 20 188 16",
    compression:
      "M12 66 L36 35 L58 58 L82 39 L104 54 L128 43 L151 51 L176 44 L188 43",
    breakout:
      "M12 67 L36 44 L58 61 L82 40 L106 57 L132 43 L151 47 L164 22 L188 12",
    trendline:
      "M12 76 L36 31 L58 64 L82 37 L105 60 L130 43 L151 57 L170 24 L188 14",
    confluence:
      "M12 72 C32 65 50 68 67 54 C86 39 98 48 113 38 C133 25 150 32 164 20 C174 14 182 13 188 11",
    rally:
      "M12 69 L31 42 L48 61 L66 45 L83 57 L100 47 L117 54 L135 45 L151 50 L166 22 L188 12",
  };

  return (
    <svg
      viewBox="0 0 200 96"
      role="img"
      aria-label={label}
      className="h-auto w-full max-w-[10rem] overflow-visible text-primary sm:max-w-none"
    >
      <g stroke="currentColor" strokeOpacity="0.13" strokeWidth="1">
        <path d="M0 24 H200 M0 48 H200 M0 72 H200" />
        <path d="M40 0 V96 M80 0 V96 M120 0 V96 M160 0 V96" />
      </g>
      {visual === "cross" ? (
        <path
          data-draw
          d="M12 25 C44 30 65 37 88 48 C112 59 141 64 188 68"
          fill="none"
          stroke="hsl(var(--muted-foreground))"
          strokeWidth="2"
          strokeLinecap="round"
        />
      ) : null}
      {visual === "trendline" ? (
        <path
          data-draw
          d="M30 27 L161 47"
          fill="none"
          stroke="hsl(var(--muted-foreground))"
          strokeWidth="1.5"
          strokeDasharray="4 4"
        />
      ) : null}
      {visual === "compression" ||
      visual === "breakout" ||
      visual === "rally" ? (
        <path
          data-draw
          d="M20 39 H158"
          fill="none"
          stroke="hsl(var(--muted-foreground))"
          strokeWidth="1.5"
          strokeDasharray="4 4"
        />
      ) : null}
      {visual === "pullback" ||
      visual === "purple" ||
      visual === "confluence" ? (
        <path
          data-draw
          d="M12 64 C54 59 87 52 118 45 C147 38 168 31 188 25"
          fill="none"
          stroke="hsl(var(--muted-foreground))"
          strokeWidth="2"
        />
      ) : null}
      <path
        data-draw
        d={pricePaths[visual]}
        fill="none"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle
        cx="188"
        cy={
          visual === "purple"
            ? 41
            : visual === "compression"
              ? 43
              : visual === "cross"
                ? 22
                : visual === "pullback"
                  ? 16
                  : 12
        }
        r="3.5"
        fill="hsl(var(--background))"
        stroke="currentColor"
        strokeWidth="2"
      />
    </svg>
  );
}
