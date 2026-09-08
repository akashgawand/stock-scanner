import {
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
  Info,
  PauseCircle,
  XCircle,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";

type BadgeVariant = "success" | "warning" | "destructive" | "info" | "neutral";

const STATUS_STYLE: Record<
  string,
  { variant: BadgeVariant; icon: typeof CheckCircle2 }
> = {
  COMPLETED: { variant: "success", icon: CheckCircle2 },
  CONNECTED: { variant: "success", icon: CheckCircle2 },
  READY: { variant: "success", icon: CheckCircle2 },
  ACTIVE: { variant: "success", icon: CheckCircle2 },
  RUNNING: { variant: "info", icon: CircleDashed },
  PROCESSING: { variant: "info", icon: CircleDashed },
  PENDING: { variant: "warning", icon: CircleDashed },
  PARTIAL: { variant: "warning", icon: AlertTriangle },
  WARNING: { variant: "warning", icon: AlertTriangle },
  PAUSED: { variant: "warning", icon: PauseCircle },
  FAILED: { variant: "destructive", icon: XCircle },
  ERROR: { variant: "destructive", icon: XCircle },
  DISCONNECTED: { variant: "destructive", icon: XCircle },
  INACTIVE: { variant: "neutral", icon: PauseCircle },
  IDLE: { variant: "neutral", icon: Info },
};

export function StatusBadge({ status }: { status: string }) {
  const normalized = status.trim().toUpperCase();
  const style = STATUS_STYLE[normalized] ?? {
    variant: "neutral" as const,
    icon: Info,
  };
  const Icon = style.icon;

  return (
    <Badge variant={style.variant} className="uppercase">
      <Icon aria-hidden="true" className="size-3" />
      {status}
    </Badge>
  );
}
