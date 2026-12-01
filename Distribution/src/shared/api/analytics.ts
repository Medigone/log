import { useFrappeGetCall, useFrappePostCall } from "frappe-react-sdk";

interface FrappeMessage<T> { message: T }

const API = "log.item_analytics_ops";

export type Quadrant = "star" | "locomotive" | "pepite" | "poids_mort";
export type AbcClass = "A" | "B" | "C";
export type AnalyticsAlertCode =
  | "negative_margin"
  | "price_below_cost"
  | "dormant"
  | "expired"
  | "expiry"
  | "low_cover"
  | "overstock"
  | "discount"
  | "estimated_cost";

/** Nature de l'impact financier : les catégories ne s'additionnent jamais. */
export type ImpactCategory = "realized_loss" | "commercial_gap" | "tied_capital" | "capital_at_risk" | "future_margin";
export type PriorityTier = "urgent" | "priority" | "planned";
export type Confidence = "high" | "medium" | "low";

export interface AnalyticsAlert {
  code: AnalyticsAlertCode;
  tone: "danger" | "warning" | "info" | "neutral";
  /** Montant en jeu (DA), égal à `impact_amount`. */
  impact: number;
  /** Mesure affichée : jours, taux ou date selon l'alerte. */
  value: number | string | null;
  /** Montant calculé en partie sur des estimations ou projeté : jamais une perte certaine. */
  estimated?: boolean;
  impact_amount?: number;
  impact_category?: ImpactCategory | null;
  /** `observed` constaté, `estimated` coûts estimés, `projected` projection. */
  basis?: "observed" | "estimated" | "projected";
  confidence?: Confidence;
  calculation_basis?: string;
  time_horizon?: "past" | "now" | "future";
  /** Délai (jours) avant que le risque se matérialise. */
  horizon_days?: number | null;
  severity?: PriorityTier | null;
  /** Rupture : faux si la marge menacée n'est pas estimable (aucune vente sur la période). */
  margin_known?: boolean;
}

export interface ItemPriority {
  tier: PriorityTier;
  /** Clé de tri : [palier, données peu fiables, -montant]. */
  rank: [number, boolean, number];
  code: AnalyticsAlertCode;
  amount: number;
  category?: ImpactCategory;
  horizon_days?: number | null;
  confidence?: Confidence;
  reason: string;
}

export interface ExpiryBatch {
  batch_no: string;
  warehouse: string;
  qty: number;
  expiry_date: string;
  days: number;
  /** Quantité probablement écoulée avant DLC ; null si le lot n'est pas évalué. */
  sellable_qty: number | null;
  /** Quantité à risque ; null si le lot n'est pas évalué. */
  at_risk_qty: number | null;
  not_evaluated_qty?: number | null;
  evaluated: boolean;
  expired: boolean;
}

/** Réceptions fournisseurs : seules les réceptions datées et non échues sont sûres. */
export interface SupplySummary {
  dated: number;
  late: number;
  undated: number;
  beyond_horizon: number;
  other_warehouse: number;
}

export interface StockoutScenario {
  horizon_days: number;
  first_shortage_in_days: number | null;
  first_shortage_date: string | null;
  depletion_date: string | null;
  stockout_days: number;
  unmet_qty: number;
  recovery_date: string | null;
  /** null : marge unitaire inconnue (aucune vente sur la période). */
  margin_at_risk: number | null;
}

export interface StockoutSimulation {
  prudent: StockoutScenario;
  optimistic: StockoutScenario;
  supply: SupplySummary;
  demand_qty: number;
  committed_qty: number;
  assumptions: string[];
}

/** Fiabilité de la marge selon la part du CA au coût estimé. */
export type CostStatus = "historical" | "high" | "moderate" | "insufficient";

export interface ItemAnalyticsRow {
  item_code: string;
  item_name: string;
  item_group: string | null;
  brand: string | null;
  stock_uom: string | null;
  disabled: boolean;
  qty: number;
  revenue: number;
  cost: number;
  margin: number;
  /** Marge / CA (taux de marque). */
  margin_rate: number | null;
  /** Marge / coût (taux de marge, comme le catalogue). */
  markup: number | null;
  cost_estimated: boolean;
  /** Lignes de BL sans coût historique (vente ou retour). */
  cost_estimated_lines: number;
  /** Part du CA (en valeur absolue) dont le coût est estimé au coût actuel. */
  cost_estimated_share: number | null;
  cost_estimated_amount: number;
  cost_estimated_revenue: number;
  cost_coverage: number | null;
  cost_status: CostStatus | null;
  /** Origine du coût de substitution : valorisation du stock, de l'article ou tarif d'achat. */
  cost_fallback_source?: "stock" | "valuation" | "buying_price" | null;
  gross_revenue: number;
  customers: number;
  deliveries: number;
  avg_price: number | null;
  list_price: number | null;
  buying_price: number | null;
  unit_cost: number | null;
  /** Tarif enregistré sur les lignes de BL x quantités (base des remises). */
  list_amount: number;
  /** Remise réellement accordée / tarif de la vente (promotions comprises). */
  discount: number | null;
  discount_amount: number;
  promo_discount_amount: number;
  commercial_discount_amount: number;
  commercial_discount: number | null;
  /** Part du CA dont le tarif de vente est connu. */
  discount_coverage: number | null;
  /** Écart du prix moyen vendu au tarif actuel : ce n'est pas une remise. */
  price_gap: number | null;
  /** Stock actuel (situation opérationnelle). */
  stock_qty: number;
  stock_value: number;
  /** Stock moyen de la période (pondéré par le temps), base de la rotation et du GMROI. */
  average_stock_value: number | null;
  average_stock_qty: number | null;
  opening_stock_value?: number | null;
  closing_stock_value?: number | null;
  stock_history_available: boolean;
  /** Position de stock actuelle (unité de stock) ; absente sous filtre client. */
  physical_qty?: number | null;
  vehicle_qty?: number | null;
  depot_qty?: number | null;
  sellable_qty?: number | null;
  reserved_qty?: number | null;
  open_order_qty?: number | null;
  committed_qty?: number | null;
  available_qty?: number | null;
  net_available_qty?: number | null;
  expired_qty?: number;
  expired_value?: number;
  expiry_sellable_qty?: number;
  expiry_not_evaluated_qty?: number;
  expiry_risk_days?: number | null;
  expiry_batches?: ExpiryBatch[];
  lead_time_days?: number | null;
  lead_time_source?: "item" | "default" | null;
  incoming_qty?: number;
  supply?: SupplySummary | null;
  stockout?: StockoutSimulation | null;
  cover_days: number | null;
  rotation: number | null;
  gmroi: number | null;
  last_sale: string | null;
  days_since_last_sale: number | null;
  expiring_qty: number;
  expiring_value: number;
  next_expiry: string | null;
  prev_revenue: number;
  prev_margin: number;
  revenue_delta: number | null;
  margin_delta: number | null;
  margin_share: number | null;
  abc: AbcClass | null;
  quadrant: Quadrant | null;
  alerts: AnalyticsAlert[];
  /** Montant de l'alerte qui fixe la priorité (jamais une somme). */
  impact: number;
  impacts?: Record<ImpactCategory, number>;
  priority?: ItemPriority | null;
}

export interface ImpactSummaryEntry {
  amount: number;
  estimated_amount: number;
  count: number;
  /** Alertes dont le montant n'est pas estimable (comptées pour 0). */
  unknown_count?: number;
  tiers: Record<PriorityTier, number>;
}

export interface AnalyticsPeriod {
  from_date: string;
  to_date: string;
  days?: number;
}

export interface CostQuality {
  estimated_lines: number;
  estimated_items: number;
  estimated_share: number | null;
  estimated_amount: number;
  coverage: number | null;
  status: CostStatus | null;
  insufficient_items: number;
}

export interface ItemAnalyticsTotals {
  revenue: number;
  cost: number;
  margin: number;
  margin_rate: number | null;
  markup: number | null;
  stock_value: number;
  average_stock_value: number | null;
  rotation: number | null;
  gmroi: number | null;
  items_without_stock_history: number;
  cost_quality: CostQuality;
  discount_amount: number;
  commercial_discount_amount: number;
  promo_discount_amount: number;
  discount: number | null;
  prev_revenue: number;
  prev_margin: number;
  revenue_delta: number | null;
  margin_delta: number | null;
  items_sold: number;
  items_in_stock: number;
  items_with_alerts: number;
}

export interface QuadrantSummary {
  count: number;
  revenue: number;
  margin: number;
  stock_value: number;
}

export interface ItemAnalyticsData {
  period: AnalyticsPeriod & { days: number };
  previous_period: AnalyticsPeriod;
  customer: string | null;
  thresholds: {
    dormant_days: number;
    low_cover_days: number;
    overstock_days: number;
    expiry_days: number;
    expiry_projection_days?: number;
    discount_rate?: number;
    default_lead_time_days?: number;
    urgent_days?: number;
    priority_days?: number;
    matrix: { margin_rate: number | null; cover_days: number | null };
  };
  /** Situation actuelle : date de référence du stock et revalorisation en attente. */
  stock: { as_of: string; valuation_pending: boolean };
  totals: ItemAnalyticsTotals;
  impact_summary?: Record<ImpactCategory, ImpactSummaryEntry>;
  opportunities: Record<Exclude<AnalyticsAlertCode, "estimated_cost">, { amount: number; count: number; category?: ImpactCategory }>;
  quadrants: Record<Quadrant, QuadrantSummary>;
  items: ItemAnalyticsRow[];
  filters: {
    item_groups: string[];
    brands: string[];
    customers: Array<{ value: string; label: string }>;
  };
}

export interface CustomerAnalyticsRow {
  customer: string;
  customer_name: string;
  revenue: number;
  cost: number;
  margin: number;
  margin_rate: number | null;
  cost_estimated: boolean;
  margin_share: number | null;
  abc: AbcClass | null;
  items: number;
  deliveries: number;
  avg_basket: number | null;
  last_purchase: string | null;
  days_since_last_purchase: number | null;
  prev_revenue: number;
  prev_margin: number;
  revenue_delta: number | null;
  margin_delta: number | null;
  top_items: Array<{ item_code: string; item_name: string; revenue: number; margin: number }>;
}

export interface CustomerAnalyticsData {
  period: AnalyticsPeriod & { days: number };
  previous_period: AnalyticsPeriod;
  totals: { customers: number; revenue: number; margin: number; margin_rate: number | null; losing_customers: number };
  customers: CustomerAnalyticsRow[];
}

export interface ItemAnalyticsDetail {
  item_code: string;
  stock_uom: string | null;
  unit_cost: number;
  list_price: number | null;
  buying_price: number | null;
  series: Array<{ month: string; qty: number; revenue: number; margin: number; cost_estimated: boolean }>;
  customers: Array<{
    customer: string;
    customer_name: string;
    qty: number;
    revenue: number;
    margin: number;
    margin_rate: number | null;
    cost_estimated: boolean;
  }>;
  customer_count: number;
  warehouses: Array<{ warehouse: string; qty: number; value: number }>;
  stock_as_of: string;
  batches: Array<{ batch_no: string; qty: number; expiry_date: string | null; warehouse?: string; in_vehicle?: boolean }>;
}

export interface AnalyticsQuery {
  fromDate: string;
  toDate: string;
  itemGroup?: string;
  brand?: string;
  customer?: string;
}

const STATIC = { revalidateOnFocus: false, revalidateIfStale: false, keepPreviousData: true } as const;

export function useItemAnalytics({ fromDate, toDate, itemGroup = "", brand = "", customer = "" }: AnalyticsQuery) {
  return useFrappeGetCall<FrappeMessage<ItemAnalyticsData>>(
    `${API}.get_item_analytics`,
    { from_date: fromDate, to_date: toDate, item_group: itemGroup, brand, customer },
    `item-analytics-${fromDate}-${toDate}-${itemGroup}-${brand}-${customer}`,
    STATIC,
  );
}

export function useCustomerAnalytics({ fromDate, toDate, itemGroup = "", brand = "" }: AnalyticsQuery, enabled = true) {
  return useFrappeGetCall<FrappeMessage<CustomerAnalyticsData>>(
    `${API}.get_customer_analytics`,
    { from_date: fromDate, to_date: toDate, item_group: itemGroup, brand },
    enabled ? `customer-analytics-${fromDate}-${toDate}-${itemGroup}-${brand}` : null,
    STATIC,
  );
}

export function useItemAnalyticsDetail(itemCode: string, fromDate: string, toDate: string) {
  return useFrappeGetCall<FrappeMessage<ItemAnalyticsDetail>>(
    `${API}.get_item_analytics_detail`,
    { item_code: itemCode, from_date: fromDate, to_date: toDate },
    `item-analytics-detail-${itemCode}-${fromDate}-${toDate}`,
    STATIC,
  );
}

// --- Paramètres --------------------------------------------------------------

export type AnalyticsSettingKey =
  | "seuil_stock_dormant_jours"
  | "seuil_couverture_faible_jours"
  | "seuil_surstock_jours"
  | "delai_reappro_defaut_jours"
  | "seuil_remise_commerciale"
  | "seuil_fiabilite_elevee"
  | "seuil_fiabilite_insuffisante"
  | "horizon_urgent_jours"
  | "horizon_prioritaire_jours";

export interface AnalyticsSettings {
  values: Record<AnalyticsSettingKey, number>;
  defaults: Record<AnalyticsSettingKey, number>;
  labels: Record<AnalyticsSettingKey, string>;
  /** Seuil DLC proche : lu dans Parametres Livraison (source unique). */
  expiry_days: number;
}

export function useAnalyticsSettings(enabled = true) {
  return useFrappeGetCall<FrappeMessage<AnalyticsSettings>>(
    `${API}.get_analytics_settings`,
    {},
    enabled ? "analytics-settings" : null,
    STATIC,
  );
}

export function useSaveAnalyticsSettings() {
  const save = useFrappePostCall<FrappeMessage<AnalyticsSettings>>(`${API}.save_analytics_settings`);
  return {
    loading: save.loading,
    save: async (values: Partial<Record<AnalyticsSettingKey, number>>) => (await save.call({ payload: values })).message,
  };
}
