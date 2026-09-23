"use client";

import { useEffect, useState } from "react";

import Link from "next/link";
import { usePathname } from "next/navigation";

import {
  BookOpenText,
  CalendarClock,
  ChartNoAxesCombined,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  FileSpreadsheet,
  Gauge,
  GitCompareArrows,
  LayoutDashboard,
  ListChecks,
  Menu,
  Radar,
  Rocket,
  ScanSearch,
  Stethoscope,
  Trophy,
} from "lucide-react";

import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

const LINKS = [
  { href: "/", label: "Command", icon: LayoutDashboard },
  { href: "/scans", label: "Results", icon: ScanSearch },
  { href: "/diagnostics", label: "Exclusion audit", icon: Stethoscope },
  { href: "/analysis", label: "Swing analyser", icon: Gauge },
  {
    href: "/fundamentals",
    label: "Fundamental rank",
    icon: ChartNoAxesCombined,
  },
  { href: "/champion-lab", label: "Champion Lab", icon: Trophy },
  { href: "/backtests", label: "Backtests", icon: ChartNoAxesCombined },
  { href: "/ema-crossover", label: "EMA crossover", icon: GitCompareArrows },
  { href: "/rally", label: "Rally scanner", icon: Rocket },
  { href: "/strategy-library", label: "Strategy guide", icon: BookOpenText },
  { href: "/watchlists", label: "Universes", icon: ListChecks },
  { href: "/csv", label: "Data import", icon: FileSpreadsheet },
  { href: "/settings", label: "Schedule", icon: CalendarClock },
] as const;

const NAV_GROUPS = [
  { label: "Operate", links: LINKS.slice(0, 3) },
  { label: "Strategies", links: LINKS.slice(3, 10) },
  { label: "Data", links: LINKS.slice(10, 12) },
  { label: "Automate", links: LINKS.slice(12) },
] as const;

const SIDEBAR_STORAGE_KEY = "purple-scanner-sidebar-collapsed";

function isCurrent(pathname: string, href: string) {
  return href === "/"
    ? pathname === "/"
    : pathname === href || pathname.startsWith(`${href}/`);
}

export function SiteNav() {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    setCollapsed(localStorage.getItem(SIDEBAR_STORAGE_KEY) === "true");
  }, []);

  function toggleSidebar() {
    setCollapsed((current) => {
      const next = !current;
      localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next));
      return next;
    });
  }

  return (
    <>
      <aside
        data-collapsed={collapsed}
        className={cn(
          "sticky top-0 z-40 hidden h-dvh shrink-0 flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground transition-[width] duration-200 motion-reduce:transition-none lg:flex",
          collapsed ? "w-20" : "w-64",
        )}
      >
        <div className="relative flex h-20 shrink-0 items-center border-b border-sidebar-border px-[1.125rem]">
          <Brand collapsed={collapsed} />
          <Button
            variant="outline"
            size="icon"
            aria-controls="desktop-navigation"
            aria-expanded={!collapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={toggleSidebar}
            className="absolute -right-[1.375rem] z-10 rounded-full border-sidebar-border bg-sidebar text-sidebar-muted shadow-md hover:bg-secondary hover:text-sidebar-foreground"
          >
            {collapsed ? (
              <ChevronRight aria-hidden="true" />
            ) : (
              <ChevronLeft aria-hidden="true" />
            )}
          </Button>
        </div>

        <nav
          id="desktop-navigation"
          aria-label="Primary"
          className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden px-3 py-3"
        >
          <NavGroups pathname={pathname} collapsed={collapsed} />
        </nav>

        <div className="shrink-0 border-t border-sidebar-border p-3">
          <div
            title={collapsed ? "Scanner ready" : undefined}
            className={cn(
              "flex min-h-11 items-center rounded-md text-xs text-sidebar-muted",
              collapsed ? "justify-center" : "gap-2 px-3",
            )}
          >
            <CircleCheck
              aria-hidden="true"
              className="size-4 shrink-0 text-success"
            />
            <span className={collapsed ? "sr-only" : undefined}>
              Scanner ready
            </span>
          </div>
          <div
            className={cn(
              "mt-1 flex min-h-11 items-center rounded-md",
              collapsed ? "justify-center" : "justify-between pl-3",
            )}
          >
            <span
              className={cn(
                "text-xs font-medium text-sidebar-muted",
                collapsed && "sr-only",
              )}
            >
              Appearance
            </span>
            <ThemeToggle />
          </div>
        </div>
      </aside>

      <MobileNavigation
        pathname={pathname}
        open={mobileOpen}
        onOpenChange={setMobileOpen}
      />
    </>
  );
}

function Brand({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <Link
      href="/"
      aria-label="Purple Scanner home"
      title={collapsed ? "Purple Scanner" : undefined}
      className={cn(
        "flex min-w-0 items-center rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        collapsed ? "justify-center" : "gap-3",
      )}
    >
      <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-highlight text-highlight-foreground shadow-sm">
        <Radar aria-hidden="true" className="size-5" />
      </span>
      <span className={cn("min-w-0", collapsed && "sr-only")}>
        <span className="block truncate text-sm font-semibold leading-4">
          Purple Scanner
        </span>
        <span className="mt-1 block truncate text-[11px] text-sidebar-muted">
          NSE operations
        </span>
      </span>
    </Link>
  );
}

function NavGroups({
  pathname,
  collapsed,
  mobile = false,
}: {
  pathname: string;
  collapsed: boolean;
  mobile?: boolean;
}) {
  return (
    <div className="space-y-3">
      {NAV_GROUPS.map((group) => (
        <section key={group.label} aria-label={group.label}>
          <p
            className={cn(
              "mb-1.5 px-3 text-[10px] font-semibold uppercase text-sidebar-muted",
              collapsed && "sr-only",
            )}
          >
            {group.label}
          </p>
          <ul className="space-y-1">
            {group.links.map((link) => {
              const Icon = link.icon;
              const active = isCurrent(pathname, link.href);
              const content = (
                <Link
                  href={link.href}
                  aria-current={active ? "page" : undefined}
                  aria-label={collapsed ? link.label : undefined}
                  title={collapsed ? link.label : undefined}
                  className={cn(
                    "relative flex min-h-11 items-center rounded-md text-sm font-medium text-sidebar-muted transition-colors duration-150 hover:bg-white/5 hover:text-sidebar-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none",
                    collapsed ? "justify-center px-0" : "gap-3 px-3",
                    active && "bg-white/[0.07] text-sidebar-foreground",
                  )}
                >
                  {active ? (
                    <span
                      aria-hidden="true"
                      className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-sidebar-active"
                    />
                  ) : null}
                  <Icon
                    aria-hidden="true"
                    className={cn(
                      "size-[18px] shrink-0",
                      active && "text-sidebar-active",
                    )}
                  />
                  <span className={cn("truncate", collapsed && "sr-only")}>
                    {link.label}
                  </span>
                </Link>
              );

              return (
                <li key={link.href}>
                  {mobile ? (
                    <DialogClose asChild>{content}</DialogClose>
                  ) : (
                    content
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}

function MobileNavigation({
  pathname,
  open,
  onOpenChange,
}: {
  pathname: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <header className="sticky top-0 z-40 flex h-16 shrink-0 items-center justify-between border-b border-border/80 bg-background/95 px-4 backdrop-blur supports-[backdrop-filter]:bg-background/85 sm:px-6 lg:hidden">
      <Brand />
      <div className="flex items-center gap-1">
        <ThemeToggle />
        <Dialog open={open} onOpenChange={onOpenChange}>
          <DialogTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Open navigation"
              aria-controls="mobile-navigation"
              aria-expanded={open}
            >
              <Menu aria-hidden="true" />
            </Button>
          </DialogTrigger>
          <DialogContent
            id="mobile-navigation"
            className="left-0 top-0 flex h-dvh w-[min(20rem,calc(100vw-2rem))] max-w-none translate-x-0 translate-y-0 flex-col gap-0 overflow-y-auto rounded-none border-y-0 border-l-0 border-sidebar-border bg-sidebar p-0 text-sidebar-foreground shadow-2xl duration-200 data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left motion-reduce:animate-none [&>button]:right-3 [&>button]:top-3 [&>button]:flex [&>button]:size-11 [&>button]:items-center [&>button]:justify-center"
          >
            <DialogHeader className="border-b border-sidebar-border px-5 py-5 pr-16 text-left">
              <DialogTitle>Navigation</DialogTitle>
              <DialogDescription className="text-sidebar-muted">
                Purple Scanner workspace
              </DialogDescription>
            </DialogHeader>
            <nav
              aria-label="Primary mobile"
              className="min-h-0 flex-1 px-3 py-4 pb-[calc(1.25rem+env(safe-area-inset-bottom))]"
            >
              <NavGroups pathname={pathname} collapsed={false} mobile />
            </nav>
            <div className="flex min-h-16 items-center gap-2 border-t border-sidebar-border px-6 text-xs text-sidebar-muted">
              <CircleCheck aria-hidden="true" className="size-4 text-success" />
              Scanner ready
            </div>
          </DialogContent>
        </Dialog>
      </div>
    </header>
  );
}
