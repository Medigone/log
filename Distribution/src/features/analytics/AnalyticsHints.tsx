import type { ReactNode } from "react";
import { Info } from "lucide-react";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { CostStatus } from "@/shared/api/analytics";
import { COST_STATUS, formatPercent } from "@/features/analytics/analyticsShared";

/** Icône « i » : détail d'un calcul, au survol ou au focus clavier. */
export function InfoHint({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <button
            type="button"
            aria-label={label}
            className="inline-grid size-4 shrink-0 place-items-center rounded-full align-middle text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
          />
        }
      >
        <Info className="size-3.5" />
      </TooltipTrigger>
      <TooltipContent className="block max-w-xs text-left leading-snug">{children}</TooltipContent>
    </Tooltip>
  );
}

/** Fiabilité de la marge ; rien n'est affiché quand tous les coûts sont historiques, sauf `always`. */
export function CostStatusBadge({
  status,
  share,
  always = false,
}: {
  status: CostStatus | null | undefined;
  share?: number | null;
  always?: boolean;
}) {
  if (!status || (status === "historical" && !always)) return null;
  const meta = COST_STATUS[status];
  const detail = share != null && status !== "historical" ? ` · ${formatPercent(share)} du CA` : "";
  return (
    <StatusBadge tone={meta.tone} size="sm">
      {meta.short}
      {detail}
    </StatusBadge>
  );
}
