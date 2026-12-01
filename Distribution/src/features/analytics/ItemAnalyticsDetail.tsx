import { LoaderCircle } from "lucide-react";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { KpiTile } from "@/components/ui/kpi-tile";
import { StatusBadge } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";
import { apiErrorMessage } from "@/shared/api/distribution";
import {
  useItemAnalyticsDetail,
  type ItemAnalyticsRow,
  type StockoutScenario,
  type StockoutSimulation,
  type SupplySummary,
} from "@/shared/api/analytics";
import { formatMoney, formatQuantity, formatShortDate } from "@/shared/format";
import { CostStatusBadge } from "@/features/analytics/AnalyticsHints";
import {
  ABC_HINTS,
  ALERT_LABELS,
  alertDetail,
  COST_STATUS,
  deltaTone,
  formatAsOf,
  formatDays,
  formatDelta,
  formatPercent,
  formatRatio,
  marginIsEstimated,
  CONFIDENCE,
  IMPACT_CATEGORIES,
  primaryAction,
  QUADRANTS,
  rankedAlerts,
  TIERS,
} from "@/features/analytics/analyticsShared";

const MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const ABC_TONE = { A: "success", B: "info", C: "neutral" } as const;

function monthLabel(value: string) {
  const [year, month] = value.split("-");
  return `${MONTHS[Number(month) - 1] ?? month} ${year?.slice(2)}`;
}

/** Fiche d'analyse d'un article, en fenêtre : chiffres clés, action, prix, marge mensuelle, stock et clients. */
export function ItemAnalyticsDetail({
  row,
  fromDate,
  toDate,
  onClose,
  customerScope = false,
  stockAsOf,
}: {
  row: ItemAnalyticsRow;
  fromDate: string;
  toDate: string;
  onClose: () => void;
  customerScope?: boolean;
  stockAsOf?: string;
}) {
  const { data, error, isLoading } = useItemAnalyticsDetail(row.item_code, fromDate, toDate);
  const detail = data?.message;
  const action = primaryAction(row);
  const delta = formatDelta(row.revenue_delta);
  const uom = detail?.stock_uom ?? row.stock_uom ?? "";
  const asOf = formatAsOf(detail?.stock_as_of ?? stockAsOf);
  const estimated = marginIsEstimated(row.cost_status);
  const turnsHint = row.stock_history_available
    ? `Sur stock moyen ${formatMoney(row.average_stock_value ?? 0)}`
    : row.qty
      ? "Historique de stock indisponible"
      : "Aucune vente sur la période";

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size="sm:max-w-6xl" className="sm:p-6">
        <DialogHeader className="pr-8">
          <div className="flex flex-wrap items-center gap-2">
            {row.quadrant && (
              <StatusBadge tone={QUADRANTS[row.quadrant].tone} size="sm">
                {QUADRANTS[row.quadrant].label}
              </StatusBadge>
            )}
            {row.abc && (
              <StatusBadge tone={ABC_TONE[row.abc]} size="sm" dot={false}>
                Classe {row.abc} · {ABC_HINTS[row.abc]}
              </StatusBadge>
            )}
            {row.disabled && <StatusBadge tone="neutral" size="sm">Désactivé</StatusBadge>}
          </div>
          <DialogTitle className="text-xl">{row.item_name}</DialogTitle>
          <DialogDescription>
            {[row.item_code, row.item_group, row.brand].filter(Boolean).join(" · ")} — du {formatShortDate(fromDate)} au{" "}
            {formatShortDate(toDate)}
          </DialogDescription>
        </DialogHeader>

        <DialogBody className="-mx-1 flex flex-col gap-5 px-1">
          <section
            aria-label="Chiffres clés"
            className={cn("grid grid-cols-2 gap-3 md:grid-cols-3", customerScope ? "xl:grid-cols-4" : "xl:grid-cols-6")}
          >
            <KpiTile
              label="CA livré HT"
              value={formatMoney(row.revenue)}
              hint={delta ? <StatusBadge tone={deltaTone(row.revenue_delta)} size="sm" dot={false}>{delta} vs période préc.</StatusBadge> : "Pas d'historique"}
            />
            <KpiTile
              label="Marge"
              value={`${estimated ? "≈ " : ""}${formatMoney(row.margin)}`}
              tone={row.margin < 0 && row.cost_status !== "insufficient" ? "danger" : "neutral"}
              hint={
                <span className="flex flex-wrap items-center gap-1.5">
                  Marque {formatPercent(row.margin_rate)} · {formatPercent(row.margin_share)} de la marge totale
                  <CostStatusBadge status={row.cost_status} share={row.cost_estimated_share} />
                </span>
              }
            />
            <KpiTile label="Quantité vendue" value={formatQuantity(row.qty)} hint={`${row.customers} clients · ${row.deliveries} BL`} />
            <KpiTile
              label={customerScope ? "Stock global (indicatif)" : "Stock actuel"}
              value={formatMoney(row.stock_value)}
              hint={`${formatQuantity(row.stock_qty)} ${uom}${customerScope ? "" : ` · ${formatDays(row.cover_days)} de couverture`} · au ${asOf}`}
            />
            {!customerScope && (
              <KpiTile
                label="Rotation"
                value={row.rotation == null ? "—" : formatRatio(row.rotation)}
                hint={turnsHint}
              />
            )}
            {!customerScope && (
              <KpiTile
                label="GMROI"
                value={row.gmroi == null ? "—" : formatRatio(row.gmroi)}
                hint={row.stock_history_available ? "Marge annuelle par DA de stock moyen" : turnsHint}
              />
            )}
          </section>

          {!customerScope && (
            <p className="-mt-2 t-meta text-muted-foreground">
              CA et marge : du {formatShortDate(fromDate)} au {formatShortDate(toDate)} (CA livré, pas facturé). Rotation et GMROI :
              coût des ventes et marge annualisés / stock moyen de la période. Stock et couverture : situation au {asOf}.
            </p>
          )}

          {(action || row.alerts.length > 0) && (
            <section aria-label="Recommandation" className="grid gap-3 rounded-lg border bg-surface-subtle/60 p-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
              {action && (
                <div>
                  <p className="t-micro text-muted-foreground">Action recommandée</p>
                  <p className="mt-1 text-base font-semibold">{action}</p>
                  {row.quadrant && <p className="t-meta text-muted-foreground">{QUADRANTS[row.quadrant].axes}</p>}
                </div>
              )}
              {row.alerts.length > 0 && (
                <ul className="flex flex-col gap-2">
                  {[...rankedAlerts(row), ...row.alerts.filter((alert) => alert.code === "estimated_cost")].map((alert) => {
                    const category = IMPACT_CATEGORIES.find((entry) => entry.key === alert.impact_category);
                    return (
                      <li key={alert.code} className="flex flex-col gap-0.5 text-sm">
                        <span className="flex flex-wrap items-center gap-2">
                          {alert.severity && (
                            <StatusBadge tone={TIERS[alert.severity].tone} size="sm" dot={false}>
                              {TIERS[alert.severity].label}
                            </StatusBadge>
                          )}
                          <StatusBadge tone={alert.tone} size="sm">{ALERT_LABELS[alert.code]}</StatusBadge>
                          <span className="text-muted-foreground">{alertDetail(alert)}</span>
                        </span>
                        {(category || alert.calculation_basis) && (
                          <span className="t-meta text-muted-foreground">
                            {[category?.label, alert.confidence ? CONFIDENCE[alert.confidence] : null, alert.calculation_basis]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          )}

          <div className="grid gap-5 lg:grid-cols-2">
            <div className="flex flex-col gap-5">
              {!customerScope && row.physical_qty != null && <AvailabilityPanel row={row} uom={uom} asOf={asOf} />}
              {!customerScope && row.stockout && <StockoutPanel simulation={row.stockout} uom={uom} />}

              <Panel title="Prix et marge">
                <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
                  <Fact label="Prix moyen vendu" value={row.avg_price == null ? "—" : formatMoney(row.avg_price, { precise: true })} />
                  <Fact
                    label="Remise accordée (tarif de la vente)"
                    value={row.discount == null ? "—" : `${formatPercent(row.discount)} · ${formatMoney(row.discount_amount)}`}
                  />
                  <Fact label="dont remises commerciales" value={formatMoney(row.commercial_discount_amount)} />
                  <Fact label="dont promotions et gratuités" value={formatMoney(row.promo_discount_amount)} />
                  <Fact label="Tarif actuel" value={row.list_price == null ? "—" : formatMoney(row.list_price, { precise: true })} />
                  <Fact label="Écart du prix moyen au tarif actuel" value={formatPercent(row.price_gap)} />
                  <Fact label="Coût unitaire actuel" value={row.unit_cost == null ? "—" : formatMoney(row.unit_cost, { precise: true })} />
                  <Fact label="Taux de marge / marque" value={`${formatPercent(row.markup)} / ${formatPercent(row.margin_rate)}`} />
                  <Fact label="Dernière vente" value={formatShortDate(row.last_sale ?? undefined)} />
                </dl>
                {row.discount_coverage != null && row.discount_coverage < 0.995 && (
                  <p className="t-meta text-muted-foreground">
                    Remises calculées sur {formatPercent(row.discount_coverage)} du CA : les autres lignes n’ont pas de tarif enregistré.
                  </p>
                )}
                <p className="t-meta text-muted-foreground">
                  L’écart au tarif actuel peut venir d’un changement de tarif : ce n’est pas une remise accordée.
                </p>
              </Panel>

              {row.cost_status && (
                <Panel title="Fiabilité des coûts">
                  <p className="flex flex-wrap items-center gap-2 text-sm">
                    <CostStatusBadge status={row.cost_status} always />
                    <span className="text-muted-foreground">{COST_STATUS[row.cost_status].hint}</span>
                  </p>
                  {row.cost_status !== "historical" && (
                    <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
                      <Fact label="Lignes de BL au coût estimé" value={String(row.cost_estimated_lines)} />
                      <Fact label="Part du CA au coût estimé" value={formatPercent(row.cost_estimated_share)} />
                      <Fact label="Coût des ventes estimé" value={`≈ ${formatMoney(row.cost_estimated_amount)}`} />
                      <Fact label="Couverture des coûts historiques" value={formatPercent(row.cost_coverage)} />
                    </dl>
                  )}
                </Panel>
              )}

              <Panel title="Marge par mois">
                {isLoading && !detail ? <Loading /> : detail ? <MonthlyBars series={detail.series} /> : null}
              </Panel>
            </div>

            <div className="flex flex-col gap-5">
              {error ? (
                <p role="alert" className="text-sm text-red-700">{apiErrorMessage(error)}</p>
              ) : isLoading && !detail ? (
                <Loading />
              ) : detail ? (
                <>
                  <Panel
                    title={`Meilleurs clients${detail.customer_count > detail.customers.length ? ` (${detail.customers.length} sur ${detail.customer_count})` : ""}`}
                  >
                    {detail.customers.length ? (
                      <table className="w-full text-sm">
                        <thead className="text-muted-foreground">
                          <tr className="border-b">
                            <th className="pb-1.5 text-left font-medium">Client</th>
                            <th className="pb-1.5 text-right font-medium">CA HT</th>
                            <th className="pb-1.5 text-right font-medium">Marque</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.customers.map((customer) => (
                            <tr key={customer.customer} className="border-b border-hairline last:border-0">
                              <td className="py-1.5 pr-3">{customer.customer_name}</td>
                              <td className="num py-1.5 text-right whitespace-nowrap">{formatMoney(customer.revenue)}</td>
                              <td className={`num py-1.5 pl-3 text-right ${customer.margin < 0 ? "text-red-700" : ""}`}>
                                {customer.cost_estimated ? "≈ " : ""}
                                {formatPercent(customer.margin_rate)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    ) : (
                      <p className="text-sm text-muted-foreground">Aucune vente sur la période.</p>
                    )}
                  </Panel>

                  <Panel title={`Stock actuel par dépôt · au ${asOf}`}>
                    {detail.warehouses.length ? (
                      <ul className="flex flex-col gap-1 text-sm">
                        {detail.warehouses.map((entry) => (
                          <li key={entry.warehouse} className="flex justify-between gap-3">
                            <span className="text-muted-foreground">{entry.warehouse}</span>
                            <span className="num shrink-0">{formatQuantity(entry.qty)} {uom}</span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-sm text-muted-foreground">Aucun stock.</p>
                    )}
                  </Panel>

                  {detail.batches.length > 0 && <BatchesPanel row={row} batches={detail.batches} />}
                </>
              ) : null}
            </div>
          </div>
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}

/** Position de stock actuelle : mêmes définitions que la saisie de commande (cf. `stock_position`). */
function AvailabilityPanel({ row, uom, asOf }: { row: ItemAnalyticsRow; uom: string; asOf: string }) {
  const qty = (value: number | null | undefined) => (value == null ? "—" : `${formatQuantity(value)} ${uom}`);
  return (
    <Panel title={`Disponibilité actuelle · au ${asOf}`}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        <Fact label="Stock physique (dépôts et véhicules)" value={qty(row.physical_qty)} />
        <Fact label="dont chargé en véhicules" value={qty(row.vehicle_qty)} />
        <Fact label="dont lots périmés au dépôt" value={qty(row.expired_qty)} />
        <Fact label="Stock vendable (dépôts, hors périmés)" value={qty(row.sellable_qty)} />
        <Fact label="Réservé pour des commandes" value={qty(row.reserved_qty)} />
        <Fact label="Commandes clients en attente" value={qty(row.open_order_qty)} />
        <Fact label="Engagements clients (par ligne)" value={qty(row.committed_qty)} />
        <Fact label="Disponible à la vente" value={qty(row.available_qty)} />
        <Fact label="Disponible net des commandes" value={qty(row.net_available_qty)} />
        <Fact label="Commandes fournisseurs à recevoir" value={qty(row.incoming_qty)} />
        <Fact
          label="Délai de réapprovisionnement"
          value={row.lead_time_days == null ? "—" : `${row.lead_time_days} j${row.lead_time_source === "default" ? " (par défaut)" : ""}`}
        />
      </dl>
      <p className="t-meta text-muted-foreground">
        Disponible à la vente = stock vendable moins les réservations. Disponible net = stock vendable moins les engagements,
        calculés ligne par ligne (le plus grand du reste à livrer et de la réservation). Le stock chargé en véhicule est déjà
        engagé en livraison.
      </p>
    </Panel>
  );
}

const SUPPLY_LABELS: Array<[keyof SupplySummary, string]> = [
  ["dated", "Datées dans l’horizon"],
  ["late", "En retard (incertaines)"],
  ["undated", "Sans date (incertaines)"],
  ["beyond_horizon", "Au-delà de l’horizon"],
  ["other_warehouse", "Vers un entrepôt hors vente"],
];

/** Simulation jour par jour de la rupture : scénario prudent, scénario optimiste et approvisionnements. */
function StockoutPanel({ simulation, uom }: { simulation: StockoutSimulation; uom: string }) {
  const { prudent, optimistic } = simulation;
  const qty = (value: number) => `${formatQuantity(value)} ${uom}`;
  const scenario = (value: StockoutScenario) =>
    value.unmet_qty > 0
      ? `${formatShortDate(value.first_shortage_date ?? undefined)} · ${value.stockout_days} j · ${qty(value.unmet_qty)} non servies`
      : "Pas de rupture prévue";
  return (
    <Panel title={`Risque de rupture · ${prudent.horizon_days} prochains jours`}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        <Fact label="Demande prévue (dont commandes)" value={`${qty(simulation.demand_qty)} (${qty(simulation.committed_qty)})`} />
        <Fact label="Stock épuisé le" value={formatShortDate(prudent.depletion_date ?? undefined)} />
        <Fact label="Scénario prudent" value={scenario(prudent)} />
        <Fact label="Retour à la disponibilité" value={prudent.unmet_qty > 0 ? formatShortDate(prudent.recovery_date ?? undefined) : "—"} />
        <Fact
          label="Marge menacée (prudent)"
          value={
            prudent.margin_at_risk == null
              ? "Non estimable (aucune vente sur la période)"
              : prudent.margin_at_risk > 0
                ? `≈ ${formatMoney(prudent.margin_at_risk)}`
                : "—"
          }
        />
        <Fact label="Scénario optimiste" value={scenario(optimistic)} />
      </dl>
      <div>
        <p className="t-micro text-muted-foreground">Commandes fournisseurs</p>
        <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
          {SUPPLY_LABELS.filter(([key]) => simulation.supply[key] > 0).map(([key, label]) => (
            <Fact key={key} label={label} value={qty(simulation.supply[key])} />
          ))}
        </dl>
      </div>
      <ul className="list-disc pl-4 t-meta text-muted-foreground">
        {simulation.assumptions.map((assumption) => (
          <li key={assumption}>{assumption}</li>
        ))}
        <li>Scénario optimiste : réceptions en retard et sans date supposées arriver aujourd’hui.</li>
      </ul>
    </Panel>
  );
}

/** Lots de la société par entrepôt ; quantité à risque selon le rythme de vente (FEFO) pour les dépôts. */
function BatchesPanel({
  row,
  batches,
}: {
  row: ItemAnalyticsRow;
  batches: Array<{ batch_no: string; qty: number; expiry_date: string | null; warehouse?: string; in_vehicle?: boolean }>;
}) {
  const risk = new Map((row.expiry_batches ?? []).map((batch) => [`${batch.batch_no}|${batch.warehouse}`, batch]));
  const today = new Date().toLocaleDateString("en-CA");
  return (
    <Panel title="Lots en stock">
      <table className="w-full text-sm">
        <thead className="text-muted-foreground">
          <tr className="border-b">
            <th className="pb-1.5 text-left font-medium">Lot</th>
            <th className="pb-1.5 text-right font-medium">Quantité</th>
            <th className="pb-1.5 text-right font-medium">DLC</th>
            <th className="pb-1.5 text-right font-medium">À risque</th>
          </tr>
        </thead>
        <tbody>
          {batches.map((batch) => {
            const projected = risk.get(`${batch.batch_no}|${batch.warehouse}`);
            const expired = batch.expiry_date != null && batch.expiry_date < today;
            return (
              <tr key={`${batch.batch_no}-${batch.warehouse}`} className="border-b border-hairline last:border-0">
                <td className="py-1.5 pr-3 text-muted-foreground">
                  {batch.batch_no}
                  {batch.warehouse && <span className="block t-meta">{batch.warehouse}{batch.in_vehicle ? " · en véhicule" : ""}</span>}
                </td>
                <td className="num py-1.5 text-right">{formatQuantity(batch.qty)}</td>
                <td className={cn("num py-1.5 pl-3 text-right", expired && "text-red-700")}>
                  {formatShortDate(batch.expiry_date ?? undefined)}
                  {expired && <span className="block t-meta">périmé</span>}
                </td>
                <td className="num py-1.5 pl-3 text-right">
                  {expired
                    ? formatQuantity(batch.qty)
                    : projected
                      ? projected.evaluated && projected.at_risk_qty != null
                        ? `≈ ${formatQuantity(projected.at_risk_qty)}`
                        : "non évalué"
                      : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="t-meta text-muted-foreground">
        À risque : quantité qui ne serait pas vendue avant la DLC, jour par jour : les commandes sortent à leur date de livraison
        (sur le lot affecté par la préparation s’il y en a un), le reste de la demande écoule les lots les plus courts d’abord.
        Une commande livrée après la DLC ne sauve pas le lot. Au-delà de 180 jours, le lot n’est pas évalué (ni écoulable, ni à
        risque).
      </p>
    </Panel>
  );
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-3 rounded-lg border p-4">
      <h3 className="t-micro text-muted-foreground">{title}</h3>
      {children}
    </section>
  );
}

function Loading() {
  return (
    <div className="grid min-h-24 place-items-center">
      <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="num text-right">{value}</dd>
    </>
  );
}

function MonthlyBars({ series }: { series: Array<{ month: string; margin: number; revenue: number; cost_estimated?: boolean }> }) {
  if (!series.length) return <p className="text-sm text-muted-foreground">Aucune vente sur la période.</p>;
  const max = Math.max(1, ...series.map((entry) => Math.abs(entry.margin)));
  return (
    <div className="flex h-44 items-end gap-2">
      {series.map((entry) => (
        <div
          key={entry.month}
          className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1"
          title={`${monthLabel(entry.month)} : marge ${entry.cost_estimated ? "estimée " : ""}${formatMoney(entry.margin)} · CA ${formatMoney(entry.revenue)}`}
        >
          <span className="num truncate text-[11px] text-muted-foreground">
            {entry.cost_estimated ? "≈ " : ""}
            {formatMoney(entry.margin)}
          </span>
          <div
            className={cn(
              "w-full max-w-16 rounded-t-sm",
              entry.margin < 0 ? "bg-red-400" : "bg-foreground/70",
              entry.cost_estimated && "opacity-50",
            )}
            style={{ height: `${Math.max(3, Math.round((Math.abs(entry.margin) / max) * 110))}px` }}
          />
          <span className="num text-[11px] text-muted-foreground">{monthLabel(entry.month)}</span>
        </div>
      ))}
    </div>
  );
}
