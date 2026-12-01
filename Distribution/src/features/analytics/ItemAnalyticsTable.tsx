import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { StatusBadge } from "@/components/ui/status-badge";
import type { ItemAnalyticsRow } from "@/shared/api/analytics";
import { formatMoney, formatQuantity } from "@/shared/format";
import { ItemAnalyticsDetail } from "@/features/analytics/ItemAnalyticsDetail";
import {
  ALERT_LABELS,
  deltaTone,
  formatDays,
  formatDelta,
  formatPercent,
  formatRatio,
  itemRank,
  marginIsEstimated,
  QUADRANTS,
  rankedAlerts,
} from "@/features/analytics/analyticsShared";

/** Rotation · GMROI ; « n.d. » quand l'historique de stock n'est pas exploitable. */
function turnsLabel(row: ItemAnalyticsRow) {
  if (!row.stock_history_available && row.rotation == null && row.qty) return "n.d.";
  return `${formatRatio(row.rotation)} · ${formatRatio(row.gmroi)}`;
}

const ABC_TONE = { A: "success", B: "info", C: "neutral" } as const;

export function ItemAnalyticsTable({
  rows,
  expanded,
  onToggle,
  fromDate,
  toDate,
  empty,
  customerScope = false,
  stockAsOf,
}: {
  rows: ItemAnalyticsRow[];
  /** Ventes d'un seul client : pas de rotation, de GMROI ni de couverture ; stock global indicatif. */
  customerScope?: boolean;
  stockAsOf?: string;
  expanded: string | null;
  onToggle: (itemCode: string) => void;
  fromDate: string;
  toDate: string;
  empty: React.ReactNode;
}) {
  const columns: Array<DataTableColumn<ItemAnalyticsRow>> = [
    {
      id: "item",
      header: "Article",
      sortValue: (row) => row.item_name,
      cell: (row) => (
        <div className="min-w-0">
          <p className="truncate font-medium">{row.item_name}</p>
          <p className="flex min-w-0 items-center gap-1.5 truncate t-meta text-subtle">
            {row.quadrant && (
              <StatusBadge tone={QUADRANTS[row.quadrant].tone} size="sm">
                {QUADRANTS[row.quadrant].label}
              </StatusBadge>
            )}
            <span className="truncate">
              {row.item_code}
              {row.brand ? ` · ${row.brand}` : ""}
            </span>
          </p>
        </div>
      ),
    },
    {
      id: "abc",
      header: "ABC",
      width: "64px",
      align: "center",
      sortValue: (row) => row.abc ?? "Z",
      cell: (row) => (row.abc ? <StatusBadge tone={ABC_TONE[row.abc]} size="sm" dot={false}>{row.abc}</StatusBadge> : "—"),
    },
    {
      id: "qty",
      header: "Qté vendue",
      width: "100px",
      align: "right",
      numeric: true,
      hideBelow: "xl",
      sortValue: (row) => row.qty,
      cell: (row) => formatQuantity(row.qty),
    },
    {
      id: "revenue",
      header: "CA HT",
      width: "120px",
      align: "right",
      numeric: true,
      hideBelow: "sm",
      sortValue: (row) => row.revenue,
      cell: (row) => formatMoney(row.revenue),
    },
    {
      id: "margin",
      header: "Marge",
      width: "130px",
      align: "right",
      numeric: true,
      sortValue: (row) => row.margin,
      cell: (row) => (
        <div title={row.cost_status && marginIsEstimated(row.cost_status) ? "Marge calculée en partie sur des coûts estimés" : undefined}>
          <p className={row.margin < 0 ? "font-medium text-red-700" : "font-medium"}>
            {marginIsEstimated(row.cost_status) ? "≈ " : ""}
            {formatMoney(row.margin)}
          </p>
          <p className="t-meta text-muted-foreground">
            {row.cost_status === "insufficient" ? "non fiable" : formatPercent(row.margin_rate)}
          </p>
        </div>
      ),
    },
    {
      id: "share",
      header: "Part marge",
      width: "96px",
      align: "right",
      numeric: true,
      hideBelow: "lg",
      sortValue: (row) => row.margin_share ?? -1,
      cell: (row) => formatPercent(row.margin_share),
    },
    {
      id: "stock",
      header: customerScope ? "Stock global" : "Stock actuel",
      width: "130px",
      align: "right",
      numeric: true,
      hideBelow: "md",
      sortValue: (row) => row.stock_value,
      cell: (row) => (
        <div>
          <p>{formatMoney(row.stock_value)}</p>
          {!customerScope && <p className="t-meta text-muted-foreground">{formatDays(row.cover_days)} de couverture</p>}
        </div>
      ),
    },
    ...(customerScope
      ? []
      : [
          {
            id: "gmroi",
            header: "Rotation · GMROI",
            width: "120px",
            align: "right",
            numeric: true,
            hideBelow: "lg",
            sortValue: (row) => row.gmroi ?? -1,
            cell: turnsLabel,
          } satisfies DataTableColumn<ItemAnalyticsRow>,
        ]),
    {
      id: "trend",
      header: "Évol. CA",
      width: "84px",
      align: "right",
      numeric: true,
      hideBelow: "xl",
      sortValue: (row) => row.revenue_delta ?? -Infinity,
      cell: (row) => {
        const delta = formatDelta(row.revenue_delta);
        return delta ? <StatusBadge tone={deltaTone(row.revenue_delta)} size="sm" dot={false}>{delta}</StatusBadge> : "—";
      },
    },
    {
      id: "alerts",
      header: "Alertes",
      width: "170px",
      hideBelow: "md",
      // Tri croissant = ordre de priorité (palier, fiabilité, montant), comme les actions prioritaires.
      sortValue: (row) => {
        const [tier, weak, amount] = itemRank(row);
        return tier * 1e15 + weak * 1e14 + amount;
      },
      cell: (row) => {
        const alerts = rankedAlerts(row);
        if (!alerts.length) return <span className="text-muted-foreground">—</span>;
        return (
          <span className="flex flex-wrap gap-1">
            {alerts.slice(0, 2).map((alert) => (
              <StatusBadge key={alert.code} tone={alert.tone} size="sm">
                {ALERT_LABELS[alert.code]}
              </StatusBadge>
            ))}
            {alerts.length > 2 && <span className="t-meta text-muted-foreground">+{alerts.length - 2}</span>}
          </span>
        );
      },
    },
  ];

  const selected = expanded ? rows.find((row) => row.item_code === expanded) : undefined;

  return (
    <>
      <DataTable
        label="Analyse par article"
        columns={columns}
        rows={rows}
        rowKey={(row) => row.item_code}
        rowTone={(row) => (row.margin < 0 ? "danger" : undefined)}
        defaultSort={{ id: "margin", direction: "desc" }}
        onRowClick={(row) => onToggle(row.item_code)}
        isRowActive={(row) => row.item_code === expanded}
        maxHeight="max-h-[70vh]"
        empty={empty}
      />
      {selected && (
        <ItemAnalyticsDetail
          row={selected}
          fromDate={fromDate}
          toDate={toDate}
          customerScope={customerScope}
          stockAsOf={stockAsOf}
          onClose={() => onToggle(selected.item_code)}
        />
      )}
    </>
  );
}
