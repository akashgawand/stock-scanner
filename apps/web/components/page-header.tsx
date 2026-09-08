import * as React from "react";

export interface PageHeaderProps {
  title: string;
  description: string;
  actions?: React.ReactNode;
  eyebrow?: string;
  meta?: React.ReactNode;
}

export function PageHeader({
  title,
  description,
  actions,
  eyebrow,
  meta,
}: PageHeaderProps) {
  return (
    <header className="flex min-h-16 flex-wrap items-start justify-between gap-3 border-b border-border/80 pb-4">
      <div className="flex min-w-0 max-w-4xl items-start gap-3">
        <span
          aria-hidden="true"
          className="mt-1 h-12 w-0.5 shrink-0 rounded-full bg-primary"
        />
        <div className="min-w-0">
          {eyebrow ? (
            <p className="section-label mb-1 text-primary">{eyebrow}</p>
          ) : null}
          <h1 className="text-2xl font-semibold leading-tight sm:text-[1.625rem]">
            {title}
          </h1>
          <p className="mt-1 max-w-3xl text-sm leading-5 text-muted-foreground">
            {description}
          </p>
          {meta ? <div className="mt-2">{meta}</div> : null}
        </div>
      </div>
      {actions ? (
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {actions}
        </div>
      ) : null}
    </header>
  );
}
