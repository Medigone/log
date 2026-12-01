import type { StatusTone } from "@/shared/design/statusTone";
import type {
  AbcClass,
  AnalyticsAlert,
  AnalyticsAlertCode,
  Confidence,
  CostStatus,
  ImpactCategory,
  ItemAnalyticsRow,
  PriorityTier,
  Quadrant,
} from "@/shared/api/analytics";
import { formatMoney, formatShortDate, formatTime } from "@/shared/format";

const PERCENT = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
const RATIO = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });
const QUANTITY = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 3 });

/** 0.123 → « 12,3 % ». */
export function formatPercent(value: number | null | undefined) {
  return value == null ? "—" : `${PERCENT.format(value * 100)} %`;
}

/** Variation signée : 0.12 → « +12 % ». */
export function formatDelta(value: number | null | undefined) {
  if (value == null) return null;
  const rounded = Math.round(value * 100);
  return `${rounded > 0 ? "+" : ""}${rounded} %`;
}

export function formatRatio(value: number | null | undefined) {
  return value == null ? "—" : RATIO.format(value);
}

export function formatDays(value: number | null | undefined) {
  if (value == null) return "—";
  return value > 999 ? "> 999 j" : `${Math.round(value)} j`;
}

/** Horodatage de la situation actuelle : « 05/10/2026 à 14:32 ». */
export function formatAsOf(value: string | null | undefined) {
  if (!value) return "—";
  const time = formatTime(value);
  return time === "—" ? formatShortDate(value) : `${formatShortDate(value)} à ${time}`;
}

/** Montant éventuellement estimé : préfixé de « ≈ ». */
export function formatEstimatedMoney(value: number, estimated: boolean | undefined) {
  return `${estimated ? "≈ " : ""}${formatMoney(value)}`;
}

export const COST_STATUS: Record<CostStatus, { label: string; short: string; tone: StatusTone; hint: string }> = {
  historical: {
    label: "Coûts historiques disponibles",
    short: "Coûts historiques",
    tone: "success",
    hint: "Toutes les sorties sont valorisées au coût enregistré sur le BL.",
  },
  high: {
    label: "Fiabilité élevée",
    short: "Coûts estimés < 5 %",
    tone: "info",
    hint: "Moins de 5 % du CA a un coût estimé au coût actuel : la marge est fiable, à quelques arrondis près.",
  },
  moderate: {
    label: "Fiabilité modérée",
    short: "Coûts estimés",
    tone: "warning",
    hint: "Entre 5 et 20 % du CA a un coût estimé (ou l'estimation repose sur le seul tarif d'achat) : la marge est un ordre de grandeur.",
  },
  insufficient: {
    label: "Fiabilité insuffisante",
    short: "Marge non fiable",
    tone: "danger",
    hint: "20 % du CA ou plus a un coût estimé, ou aucun coût de substitution fiable n'existe : la marge n'est pas exploitable et aucune perte n'est signalée.",
  },
};

/** La marge repose-t-elle (en partie) sur des coûts estimés ? */
export function marginIsEstimated(status: CostStatus | null | undefined) {
  return status != null && status !== "historical";
}

/** Libellés figés expliquant la temporalité des chiffres. */
export const TEMPORALITY = {
  revenue: "CA livré : bons de livraison validés sur la période, retours déduits. Ce n'est pas le CA facturé.",
  turns:
    "Calculé sur le stock moyen de la période (valeur fin de journée moyenne, reconstituée depuis le grand livre de stock), et non sur le stock actuel.",
  current: "Situation actuelle, indépendante de la période choisie.",
} as const;

export function deltaTone(value: number | null | undefined): StatusTone {
  if (value == null || Math.abs(value) < 0.005) return "neutral";
  return value > 0 ? "success" : "danger";
}

export const QUADRANTS: Record<Quadrant, { label: string; axes: string; action: string; tone: StatusTone }> = {
  star: { label: "Stars", axes: "Marge forte · rotation rapide", action: "Protéger : ne jamais tomber en rupture", tone: "success" },
  locomotive: { label: "Locomotives", axes: "Rotation rapide · marge faible", action: "Revoir le prix ou négocier l’achat", tone: "warning" },
  pepite: { label: "Pépites", axes: "Marge forte · rotation lente", action: "Pousser : promo, commerciaux, Store", tone: "info" },
  poids_mort: { label: "Poids morts", axes: "Marge faible · rotation lente", action: "Déstocker ou déréférencer", tone: "danger" },
};

/** Ordre d'affichage de la matrice : ligne du haut = marge forte. */
export const QUADRANT_ORDER: Quadrant[] = ["pepite", "star", "poids_mort", "locomotive"];

export const ABC_HINTS: Record<AbcClass, string> = {
  A: "80 % de la marge",
  B: "15 % suivants",
  C: "5 % restants",
};

export const ALERT_LABELS: Record<AnalyticsAlertCode, string> = {
  negative_margin: "Vendu à perte",
  price_below_cost: "Tarif sous le coût",
  dormant: "Stock dormant",
  expired: "Lots périmés",
  expiry: "Risque de péremption",
  low_cover: "Risque de rupture",
  overstock: "Surstock",
  discount: "Remises élevées",
  estimated_cost: "Coût estimé",
};

/**
 * Catégories d'impact financier, dans l'ordre d'affichage. Elles ne s'additionnent jamais :
 * une perte constatée, un capital immobilisé et une marge future n'ont ni la même nature ni la même certitude.
 */
export const IMPACT_CATEGORIES: Array<{
  key: ImpactCategory;
  label: string;
  hint: string;
  nature: string;
  codes: AnalyticsAlertCode[];
}> = [
  { key: "realized_loss", label: "Pertes réalisées", hint: "Marge négative constatée", nature: "sur la période", codes: ["negative_margin"] },
  { key: "commercial_gap", label: "Écarts commerciaux", hint: "Remises commerciales accordées", nature: "sur la période", codes: ["discount"] },
  { key: "tied_capital", label: "Capital immobilisé", hint: "Stock dormant ou excédentaire", nature: "situation actuelle", codes: ["dormant", "overstock"] },
  { key: "capital_at_risk", label: "Capital menacé", hint: "Lots périmés ou non écoulés avant DLC", nature: "situation actuelle", codes: ["expired", "expiry"] },
  { key: "future_margin", label: "Marge future menacée", hint: "Rupture probable, tarif sous le coût", nature: "projection", codes: ["low_cover", "price_below_cost"] },
];

export const TIERS: Record<PriorityTier, { label: string; tone: StatusTone; hint: string }> = {
  urgent: { label: "Urgent", tone: "danger", hint: "Lots périmés, ou risque attendu sous l'horizon urgent" },
  priority: { label: "Prioritaire", tone: "warning", hint: "Perte constatée, tarif sous le coût, ou risque sous l'horizon prioritaire" },
  planned: { label: "À planifier", tone: "neutral", hint: "Capital immobilisé, écarts commerciaux, risques plus lointains" },
};

export const CONFIDENCE: Record<Confidence, string> = {
  high: "Données fiables",
  medium: "Estimation",
  low: "Données peu fiables",
};

/** Phrase courte expliquant une alerte, avec sa mesure. Un montant estimé est toujours précédé de « ≈ ». */
export function alertDetail(alert: AnalyticsAlert): string {
  const value = alert.value;
  const amount = formatEstimatedMoney(alert.impact, alert.estimated);
  switch (alert.code) {
    case "negative_margin":
      return alert.estimated
        ? `${amount} de perte estimée sur la période (coûts en partie estimés)`
        : `${amount} perdus sur la période`;
    case "price_below_cost":
      return `Tarif ${formatPercent(Number(value))} sous le coût actuel · ${amount} par mois au rythme actuel`;
    case "dormant":
      return `${value == null ? "Jamais vendu" : `${value} j sans vente`} · ${formatMoney(alert.impact)} immobilisés`;
    case "expired":
      return `${formatQuantityShort(Number(value))} en lots périmés · ${formatMoney(alert.impact)}`;
    case "expiry":
      return `${amount} probablement invendus avant DLC${alert.horizon_days != null ? ` (première échéance dans ${alert.horizon_days} j)` : ""}`;
    case "low_cover":
      return alert.margin_known === false
        ? `Rupture prévue dans ${formatDays(Number(value) + 1)} · marge menacée non estimable (aucune vente sur la période)`
        : `Rupture prévue dans ${formatDays(Number(value) + 1)} · ${amount} de marge menacée (retardée ou perdue)`;
    case "overstock":
      return `${formatDays(Number(value))} de stock · ${formatMoney(alert.impact)} en excès`;
    case "discount":
      return `Remises commerciales : ${formatPercent(Number(value))} du tarif de la vente · ${formatMoney(alert.impact)} accordés`;
    case "estimated_cost":
      return value == null
        ? "Coût de certaines sorties estimé au coût actuel"
        : `Coût estimé au coût actuel sur ${formatPercent(Number(value))} du CA`;
  }
}

function formatQuantityShort(value: number) {
  return Number.isFinite(value) ? `${QUANTITY.format(value)} u.` : "—";
}

const ACTIONS: Record<AnalyticsAlertCode, string> = {
  negative_margin: "Corriger le prix de vente ou le prix d’achat",
  price_below_cost: "Relever le tarif au-dessus du coût",
  dormant: "Écouler (promo, retour fournisseur) ou déréférencer",
  expired: "Retirer les lots périmés de la vente et traiter la perte",
  expiry: "Écouler en priorité les lots courts",
  low_cover: "Réapprovisionner",
  overstock: "Suspendre les achats et pousser les ventes",
  discount: "Encadrer les remises accordées",
  estimated_cost: "",
};

/** Action recommandée : celle de l'alerte prioritaire, sinon la consigne du quadrant. */
export function primaryAction(row: ItemAnalyticsRow): string | null {
  const code = row.priority?.code ?? rankedAlerts(row)[0]?.code;
  if (code) return ACTIONS[code];
  return row.quadrant ? QUADRANTS[row.quadrant].action : null;
}

const TIER_ORDER: PriorityTier[] = ["urgent", "priority", "planned"];

/** Clé de tri explicable : palier, puis données fiables avant peu fiables, puis montant décroissant. */
export function alertRank(alert: AnalyticsAlert): [number, number, number] {
  return [
    alert.severity ? TIER_ORDER.indexOf(alert.severity) : TIER_ORDER.length,
    alert.confidence === "low" ? 1 : 0,
    -alert.impact,
  ];
}

function compareRank(a: readonly number[], b: readonly number[]) {
  for (let index = 0; index < a.length; index += 1) {
    if (a[index] !== b[index]) return a[index] - b[index];
  }
  return 0;
}

/** Alertes métier de l'article (hors fiabilité des coûts), dans l'ordre de priorité. */
export function rankedAlerts(row: ItemAnalyticsRow) {
  return row.alerts.filter((alert) => alert.code !== "estimated_cost").sort((a, b) => compareRank(alertRank(a), alertRank(b)));
}

/** Rang de l'article (pour trier un tableau) : celui de son alerte prioritaire. */
export function itemRank(row: ItemAnalyticsRow): [number, number, number] {
  if (row.priority) return [TIER_ORDER.indexOf(row.priority.tier), row.priority.rank[1] ? 1 : 0, -row.priority.amount];
  const main = rankedAlerts(row)[0];
  return main ? alertRank(main) : [TIER_ORDER.length, 0, 0];
}

export type AlertFilter = AnalyticsAlertCode | "any" | "";

export interface ItemFilters {
  search: string;
  quadrant: Quadrant | "";
  abc: AbcClass | "";
  alert: AlertFilter;
  category: ImpactCategory | "";
}

export const EMPTY_FILTERS: ItemFilters = { search: "", quadrant: "", abc: "", alert: "", category: "" };

export function filterItems(rows: ItemAnalyticsRow[], filters: ItemFilters) {
  const term = filters.search.trim().toLowerCase();
  return rows.filter((row) => {
    if (term && !`${row.item_code} ${row.item_name} ${row.brand ?? ""}`.toLowerCase().includes(term)) return false;
    if (filters.quadrant && row.quadrant !== filters.quadrant) return false;
    if (filters.abc && row.abc !== filters.abc) return false;
    if (filters.category && !row.alerts.some((alert) => alert.impact_category === filters.category)) return false;
    if (filters.alert === "any") return row.alerts.some((alert) => alert.code !== "estimated_cost");
    if (filters.alert) return row.alerts.some((alert) => alert.code === filters.alert);
    return true;
  });
}

/**
 * Articles à traiter en premier : palier (urgent, prioritaire, à planifier), puis fiabilité des données,
 * puis montant de l'alerte prioritaire. Un article sans montant en jeu n'y figure pas.
 */
export function priorityActions(rows: ItemAnalyticsRow[], limit = 8) {
  return rows
    .filter((row) => row.impact > 0)
    .sort((a, b) => compareRank(itemRank(a), itemRank(b)))
    .slice(0, limit);
}

// --- Périodes ----------------------------------------------------------------

export type PeriodPreset = "30" | "90" | "365" | "year" | "custom";

export const PERIOD_PRESETS: Array<{ value: Exclude<PeriodPreset, "custom">; label: string }> = [
  { value: "30", label: "30 j" },
  { value: "90", label: "90 j" },
  { value: "365", label: "12 mois" },
  { value: "year", label: "Année" },
];

function isoDay(date: Date) {
  return date.toLocaleDateString("en-CA");
}

export function presetRange(preset: Exclude<PeriodPreset, "custom">, today = new Date()) {
  const to = isoDay(today);
  if (preset === "year") return { from: `${today.getFullYear()}-01-01`, to };
  const start = new Date(today);
  start.setDate(start.getDate() - Number(preset) + 1);
  return { from: isoDay(start), to };
}

// --- Export ------------------------------------------------------------------

function csvCell(value: unknown) {
  if (value == null) return "";
  const text = typeof value === "number" ? String(value).replace(".", ",") : String(value);
  return /[";\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

/** Export article ; `stockAsOf` date les colonnes de stock actuel (situation, non historique). */
export function itemsCsv(rows: ItemAnalyticsRow[], stockAsOf?: string) {
  const current = stockAsOf ? `Stock actuel au ${formatShortDate(stockAsOf)}` : "Stock actuel";
  const columns: Array<[string, (row: ItemAnalyticsRow) => unknown]> = [
    ["Code", (row) => row.item_code],
    ["Article", (row) => row.item_name],
    ["Groupe", (row) => row.item_group],
    ["Marque", (row) => row.brand],
    ["Classe ABC", (row) => row.abc],
    ["Quadrant", (row) => (row.quadrant ? QUADRANTS[row.quadrant].label : "")],
    ["Qté vendue", (row) => row.qty],
    ["CA livré HT", (row) => row.revenue],
    ["Coût des ventes", (row) => row.cost],
    ["Marge", (row) => row.margin],
    ["Taux de marque", (row) => row.margin_rate],
    ["Taux de marge", (row) => row.markup],
    ["Part de la marge", (row) => row.margin_share],
    ["Fiabilité des coûts", (row) => (row.cost_status ? COST_STATUS[row.cost_status].label : "")],
    ["Part du CA au coût estimé", (row) => row.cost_estimated_share],
    ["Coût estimé (DA)", (row) => row.cost_estimated_amount],
    ["Remise accordée (DA)", (row) => row.discount_amount],
    ["Taux de remise", (row) => row.discount],
    ["dont remises commerciales (DA)", (row) => row.commercial_discount_amount],
    ["dont promotions (DA)", (row) => row.promo_discount_amount],
    ["Écart au tarif actuel", (row) => row.price_gap],
    ["Stock début période (valeur)", (row) => row.opening_stock_value],
    ["Stock fin période (valeur)", (row) => row.closing_stock_value],
    ["Stock moyen période (valeur)", (row) => row.average_stock_value],
    ["Rotation (stock moyen)", (row) => row.rotation],
    ["GMROI (stock moyen)", (row) => row.gmroi],
    [`${current} (qté)`, (row) => row.stock_qty],
    [`${current} (valeur)`, (row) => row.stock_value],
    ["Couverture actuelle (j)", (row) => row.cover_days],
    ["Stock en véhicules (qté)", (row) => row.vehicle_qty],
    ["Réservé (qté)", (row) => row.reserved_qty],
    ["Commandes en attente (qté)", (row) => row.open_order_qty],
    ["Lots périmés (qté)", (row) => row.expired_qty],
    ["Disponible à la vente (qté)", (row) => row.available_qty],
    ["Disponible net (qté)", (row) => row.net_available_qty],
    ["Commandes fournisseurs (qté)", (row) => row.incoming_qty],
    ["dont réceptions en retard (qté)", (row) => row.supply?.late],
    ["dont réceptions sans date (qté)", (row) => row.supply?.undated],
    ["Première rupture prévue", (row) => row.stockout?.prudent.first_shortage_date],
    ["Quantité non servie à date (prudent)", (row) => row.stockout?.prudent.unmet_qty],
    ["Lots non évalués (qté)", (row) => row.expiry_not_evaluated_qty],
    ["Délai de réappro (j)", (row) => row.lead_time_days],
    ["Dernière vente", (row) => row.last_sale],
    ["Évolution CA", (row) => row.revenue_delta],
    ["Alertes", (row) => row.alerts.map((alert) => ALERT_LABELS[alert.code]).join(", ")],
    ...IMPACT_CATEGORIES.map(
      ({ key, label }) => [`${label} (DA)`, (row: ItemAnalyticsRow) => row.impacts?.[key] ?? null] as [string, (row: ItemAnalyticsRow) => unknown],
    ),
    ["Priorité", (row) => (row.priority ? TIERS[row.priority.tier].label : "")],
    ["Justification", (row) => row.priority?.reason],
    ["Action", (row) => primaryAction(row)],
  ];
  const lines = [columns.map(([label]) => label), ...rows.map((row) => columns.map(([, read]) => read(row)))];
  return lines.map((line) => line.map(csvCell).join(";")).join("\n");
}

export function downloadCsv(filename: string, content: string) {
  const blob = new Blob(["\uFEFF", content], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}
