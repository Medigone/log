import { useMemo, useState } from "react";
import {
  AlertTriangle,
  Banknote,
  Boxes,
  CalendarRange,
  Download,
  Gauge,
  HandCoins,
  LoaderCircle,
  RefreshCw,
  Search,
  SlidersHorizontal,
  TrendingUp,
  TriangleAlert,
  X,
} from "lucide-react";
import { DateRangeFilter } from "@/components/DateRangeFilter";
import { FilterSelect } from "@/components/FilterSelect";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { KpiTile } from "@/components/ui/kpi-tile";
import { PageHeader } from "@/components/ui/page-header";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Toolbar } from "@/components/ui/toolbar";
import { cn } from "@/lib/utils";
import { apiErrorMessage } from "@/shared/api/distribution";
import {
  useItemAnalytics,
  type AbcClass,
  type ImpactCategory,
  type ItemAnalyticsData,
  type ItemAnalyticsRow,
  type Quadrant,
} from "@/shared/api/analytics";
import { formatMoney, formatShortDate } from "@/shared/format";
import { CostStatusBadge, InfoHint } from "@/features/analytics/AnalyticsHints";
import { AnalyticsSettingsDialog } from "@/features/analytics/AnalyticsSettingsDialog";
import { CustomerAnalyticsTable } from "@/features/analytics/CustomerAnalyticsTable";
import { DecisionPanel } from "@/features/analytics/DecisionPanel";
import { ItemAnalyticsTable } from "@/features/analytics/ItemAnalyticsTable";
import {
  ABC_HINTS,
  ALERT_LABELS,
  COST_STATUS,
  deltaTone,
  downloadCsv,
  EMPTY_FILTERS,
  filterItems,
  formatAsOf,
  formatDelta,
  formatPercent,
  formatRatio,
  itemsCsv,
  IMPACT_CATEGORIES,
  marginIsEstimated,
  PERIOD_PRESETS,
  presetRange,
  QUADRANTS,
  TEMPORALITY,
  type AlertFilter,
  type ItemFilters,
  type PeriodPreset,
} from "@/features/analytics/analyticsShared";

type Tab = "decisions" | "articles" | "clients";

const QUADRANT_OPTIONS = [
  { value: "", label: "Tous les quadrants" },
  ...(Object.keys(QUADRANTS) as Quadrant[]).map((value) => ({ value, label: QUADRANTS[value].label })),
];
const ABC_OPTIONS = [
  { value: "", label: "Toutes les classes" },
  ...(["A", "B", "C"] as AbcClass[]).map((value) => ({ value, label: `${value} · ${ABC_HINTS[value]}` })),
];
const ALERT_OPTIONS = [
  { value: "", label: "Toutes" },
  { value: "any", label: "Avec alerte" },
  ...(Object.keys(ALERT_LABELS) as Array<keyof typeof ALERT_LABELS>).map((value) => ({ value, label: ALERT_LABELS[value] })),
];

const CATEGORY_OPTIONS = [
  { value: "", label: "Toutes les natures" },
  ...IMPACT_CATEGORIES.map((entry) => ({ value: entry.key, label: entry.label })),
];

function namesToOptions(names: string[] | undefined, allLabel: string) {
  return [{ value: "", label: allLabel }, ...(names ?? []).map((name) => ({ value: name, label: name }))];
}

export function ItemAnalyticsPage() {
  const [preset, setPreset] = useState<PeriodPreset>("90");
  const [range, setRange] = useState(() => presetRange("90"));
  const [draftRange, setDraftRange] = useState(range);
  const [itemGroup, setItemGroup] = useState("");
  const [brand, setBrand] = useState("");
  const [customer, setCustomer] = useState("");
  const [tab, setTab] = useState<Tab>("decisions");
  const [filters, setFilters] = useState<ItemFilters>(EMPTY_FILTERS);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const query = { fromDate: range.from, toDate: range.to, itemGroup, brand, customer };
  const { data, error, isLoading, isValidating, mutate } = useItemAnalytics(query);
  const result = data?.message;
  const rows = useMemo(() => filterItems(result?.items ?? [], filters), [result, filters]);
  const customerLabel = result?.filters.customers.find((option) => option.value === customer)?.label ?? customer;

  const pickPreset = (value: Exclude<PeriodPreset, "custom">) => {
    const next = presetRange(value);
    setPreset(value);
    setRange(next);
    setDraftRange(next);
  };
  const pickRange = (next: { from: string; to: string }) => {
    setDraftRange(next);
    if (next.from && next.to) {
      setPreset("custom");
      setRange(next);
    }
  };
  const showArticles = (next: Partial<ItemFilters>) => {
    setFilters({ ...EMPTY_FILTERS, ...next });
    setExpanded(null);
    setTab("articles");
  };
  const openItem = (row: ItemAnalyticsRow) => {
    setFilters({ ...EMPTY_FILTERS, search: row.item_code });
    setExpanded(row.item_code);
    setTab("articles");
  };
  const exportCsv = () => downloadCsv(`analyse-articles-${range.from}-${range.to}.csv`, itemsCsv(rows, result?.stock.as_of));

  return (
    <>
      <PageHeader
        eyebrow="Pilotage"
        title="Aide à la décision"
        description="Ce qui rapporte, ce qui tourne, ce qui immobilise votre trésorerie, et quoi faire pour augmenter la marge."
        actions={
          <>
            <Button variant="outline" onClick={() => setSettingsOpen(true)}>
              <SlidersHorizontal /> Paramètres
            </Button>
            <Button variant="outline" onClick={exportCsv} disabled={!rows.length}>
              <Download /> Exporter
            </Button>
            <Button variant="outline" onClick={() => void mutate()} disabled={isValidating}>
              {isValidating ? <LoaderCircle className="animate-spin" /> : <RefreshCw />}
              Actualiser
            </Button>
          </>
        }
      />

      {settingsOpen && <AnalyticsSettingsDialog onClose={() => setSettingsOpen(false)} onSaved={() => void mutate()} />}

      <Toolbar>
        <div className="flex items-center gap-0.5 rounded-md border bg-background p-0.5" role="group" aria-label="Période rapide">
          {PERIOD_PRESETS.map((option) => (
            <Button
              key={option.value}
              size="sm"
              variant={preset === option.value ? "default" : "ghost"}
              aria-pressed={preset === option.value}
              onClick={() => pickPreset(option.value)}
            >
              {option.label}
            </Button>
          ))}
        </div>
        <DateRangeFilter from={draftRange.from} to={draftRange.to} onChange={pickRange} />
        <FilterSelect label="Groupe" value={itemGroup} onChange={setItemGroup} options={namesToOptions(result?.filters.item_groups, "Tous les groupes")} />
        <FilterSelect label="Marque" value={brand} onChange={setBrand} options={namesToOptions(result?.filters.brands, "Toutes les marques")} />
        <FilterSelect
          label="Client"
          value={customer}
          onChange={setCustomer}
          options={[{ value: "", label: "Tous les clients" }, ...(result?.filters.customers ?? [])]}
        />
      </Toolbar>

      {customer && (
        <p className="flex flex-wrap items-center gap-2 rounded-md border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-900">
          Analyse limitée aux ventes à <strong>{customerLabel}</strong> : rotation, GMROI, couverture, matrice et alertes de stock
          ne sont pas calculés pour un seul client. Le stock affiché est celui de toute l’entreprise, à titre indicatif.
          <Button variant="ghost" size="sm" onClick={() => setCustomer("")}>
            <X /> Tous les clients
          </Button>
        </p>
      )}

      {error ? (
        <p role="alert" className="flex gap-2 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <AlertTriangle className="size-4 shrink-0" />
          {apiErrorMessage(error)}
        </p>
      ) : null}

      {result && <DataScope data={result} />}
      <Kpis data={result} onShowAlerts={() => showArticles({ alert: "any" })} />
      {result && <ImpactCategories data={result} onPick={(category) => showArticles({ category })} />}

      <Tabs value={tab} onValueChange={(value) => setTab(String(value || "decisions") as Tab)} aria-label="Vues de l'analyse">
        <TabsList variant="line">
          <TabsTrigger value="decisions">Décisions</TabsTrigger>
          <TabsTrigger value="articles">Articles</TabsTrigger>
          <TabsTrigger value="clients">Clients</TabsTrigger>
        </TabsList>

        <TabsContent value="decisions" className="pt-2">
          {result ? (
            <DecisionPanel data={result} onPickQuadrant={(quadrant) => showArticles({ quadrant })} onOpenItem={openItem} />
          ) : isLoading ? (
            <div className="grid min-h-60 place-items-center">
              <LoaderCircle className="size-6 animate-spin text-muted-foreground" />
            </div>
          ) : null}
        </TabsContent>

        <TabsContent value="articles" className="flex flex-col gap-3 pt-2">
          <Toolbar>
            <InputGroup className="min-w-48 flex-1 bg-background">
              <InputGroupAddon>
                <Search />
              </InputGroupAddon>
              <InputGroupInput
                value={filters.search}
                onChange={(event) => setFilters((current) => ({ ...current, search: event.target.value }))}
                placeholder="Désignation, code ou marque…"
                aria-label="Rechercher un article"
              />
            </InputGroup>
            <FilterSelect
              label="Quadrant"
              value={filters.quadrant}
              onChange={(value) => setFilters((current) => ({ ...current, quadrant: value as Quadrant | "" }))}
              options={QUADRANT_OPTIONS}
            />
            <FilterSelect
              label="Classe"
              value={filters.abc}
              onChange={(value) => setFilters((current) => ({ ...current, abc: value as AbcClass | "" }))}
              options={ABC_OPTIONS}
            />
            <FilterSelect
              label="Alerte"
              value={filters.alert}
              onChange={(value) => setFilters((current) => ({ ...current, alert: value as AlertFilter }))}
              options={ALERT_OPTIONS}
            />
            <FilterSelect
              label="Nature"
              value={filters.category}
              onChange={(value) => setFilters((current) => ({ ...current, category: value as ImpactCategory | "" }))}
              options={CATEGORY_OPTIONS}
            />
            {(filters.search || filters.quadrant || filters.abc || filters.alert || filters.category) && (
              <Button variant="ghost" size="sm" onClick={() => setFilters(EMPTY_FILTERS)}>
                <X /> Effacer
              </Button>
            )}
            <span className="ml-auto t-meta text-muted-foreground">
              {rows.length} article{rows.length > 1 ? "s" : ""}
            </span>
          </Toolbar>
          {isLoading && !result ? (
            <div className="grid min-h-60 place-items-center">
              <LoaderCircle className="size-6 animate-spin text-muted-foreground" />
            </div>
          ) : (
            <ItemAnalyticsTable
              rows={rows}
              customerScope={Boolean(result?.customer)}
              stockAsOf={result?.stock.as_of}
              expanded={expanded}
              onToggle={(code) => setExpanded((current) => (current === code ? null : code))}
              fromDate={range.from}
              toDate={range.to}
              empty={<EmptyState icon={Boxes} title="Aucun article ne correspond" description="Modifiez la période ou les filtres." />}
            />
          )}
        </TabsContent>

        <TabsContent value="clients" className="pt-2">
          {tab === "clients" && (
            <CustomerAnalyticsTable
              query={{ fromDate: range.from, toDate: range.to, itemGroup, brand }}
              onShowItems={(value) => {
                setCustomer(value);
                showArticles({});
              }}
            />
          )}
        </TabsContent>
      </Tabs>
    </>
  );
}

/** Temporalité des chiffres et fiabilité des données, en une ligne (détails au survol). */
function DataScope({ data }: { data: ItemAnalyticsData }) {
  const quality = data.totals.cost_quality;
  const warnings: string[] = [];
  if (marginIsEstimated(quality.status)) {
    warnings.push(
      `${formatPercent(quality.estimated_share)} du CA livré a un coût estimé au coût actuel (≈ ${formatMoney(quality.estimated_amount)} de coût des ventes, ${quality.estimated_items} article${quality.estimated_items > 1 ? "s" : ""}).`,
    );
  }
  if (quality.insufficient_items) {
    warnings.push(
      `${quality.insufficient_items} article${quality.insufficient_items > 1 ? "s ont" : " a"} une marge non exploitable : aucune alerte de perte n’est émise pour ${quality.insufficient_items > 1 ? "eux" : "lui"}.`,
    );
  }
  if (data.totals.items_without_stock_history) {
    warnings.push(
      `${data.totals.items_without_stock_history} article${data.totals.items_without_stock_history > 1 ? "s" : ""} vendu${data.totals.items_without_stock_history > 1 ? "s" : ""} sans historique de stock cohérent : rotation et GMROI non disponibles, exclus des totaux.`,
    );
  }
  if (data.stock.valuation_pending) {
    warnings.push("Une revalorisation du stock est en attente ou en échec : coûts et valeurs de stock peuvent encore évoluer.");
  }
  return (
    <section aria-label="Périmètre des données" className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 t-meta text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <CalendarRange className="size-3.5" />
          Performance du {formatShortDate(data.period.from_date)} au {formatShortDate(data.period.to_date)}
          <InfoHint label="À propos de la performance">
            {TEMPORALITY.revenue} Rotation et GMROI : {TEMPORALITY.turns.charAt(0).toLowerCase() + TEMPORALITY.turns.slice(1)}
          </InfoHint>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <Boxes className="size-3.5" />
          Stock et alertes : situation au {formatAsOf(data.stock.as_of)}
          <InfoHint label="À propos de la situation actuelle">
            {TEMPORALITY.current} Les alertes de stock (dormant, surstock, rupture, péremption) portent sur aujourd’hui, pas sur la
            fin de la période.
          </InfoHint>
        </span>
        {quality.status && (
          <span className="inline-flex items-center gap-1.5">
            <CostStatusBadge status={quality.status} always />
            <InfoHint label="À propos de la fiabilité des coûts">{COST_STATUS[quality.status].hint}</InfoHint>
          </span>
        )}
      </div>
      {warnings.length > 0 && (
        <ul
          aria-label="Fiabilité des données"
          className="flex flex-col gap-0.5 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"
        >
          {warnings.map((warning) => (
            <li key={warning} className="flex gap-2">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
              {warning}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Kpis({ data, onShowAlerts }: { data?: ItemAnalyticsData; onShowAlerts: () => void }) {
  const totals = data?.totals;
  const customerScope = Boolean(data?.customer);
  const previous = data ? `vs ${formatShortDate(data.previous_period.from_date)} – ${formatShortDate(data.previous_period.to_date)}` : undefined;
  const delta = (value: number | null | undefined) => {
    const text = formatDelta(value);
    return text ? <StatusBadge tone={deltaTone(value)} size="sm" dot={false}>{text}</StatusBadge> : null;
  };
  const marginEstimated = marginIsEstimated(totals?.cost_quality.status);
  const averageStock = totals?.average_stock_value != null ? `Stock moyen ${formatMoney(totals.average_stock_value)}` : "Stock moyen";
  return (
    <section
      aria-label="Indicateurs de rentabilité"
      className={cn("grid gap-3 sm:grid-cols-2", customerScope ? "lg:grid-cols-4" : "lg:grid-cols-3 2xl:grid-cols-6")}
    >
      <KpiTile
        icon={Banknote}
        label={
          <span className="inline-flex items-center gap-1">
            CA livré HT <InfoHint label="Définition du CA livré">{TEMPORALITY.revenue}</InfoHint>
          </span>
        }
        value={totals ? formatMoney(totals.revenue) : "—"}
        hint={totals ? <span className="flex flex-wrap items-center gap-1.5">{delta(totals.revenue_delta)}{previous}</span> : undefined}
      />
      <KpiTile
        icon={HandCoins}
        tone={totals && totals.margin < 0 ? "danger" : "neutral"}
        label="Marge brute"
        value={totals ? `${marginEstimated ? "≈ " : ""}${formatMoney(totals.margin)}` : "—"}
        hint={
          totals ? (
            <span className="flex flex-wrap items-center gap-1.5">
              {delta(totals.margin_delta)}Taux de marque {formatPercent(totals.margin_rate)}
              <CostStatusBadge status={totals.cost_quality.status} share={totals.cost_quality.estimated_share} />
            </span>
          ) : undefined
        }
      />
      <KpiTile
        icon={Boxes}
        label={customerScope ? "Stock global (indicatif)" : "Stock actuel"}
        value={totals ? formatMoney(totals.stock_value) : "—"}
        hint={
          totals
            ? `${totals.items_in_stock} articles en stock · au ${formatAsOf(data?.stock.as_of)}`
            : undefined
        }
      />
      {!customerScope && (
        <KpiTile
          icon={Gauge}
          label={
            <span className="inline-flex items-center gap-1">
              Rotation annuelle <InfoHint label="Calcul de la rotation">Coût des ventes annualisé / stock moyen de la période. {TEMPORALITY.turns}</InfoHint>
            </span>
          }
          value={totals?.rotation != null ? `${formatRatio(totals.rotation)}×` : "—"}
          hint={totals ? `${averageStock} sur la période` : undefined}
        />
      )}
      {!customerScope && (
        <KpiTile
          icon={TrendingUp}
          tone={totals?.gmroi != null && totals.gmroi < 1 ? "warning" : "neutral"}
          label={
            <span className="inline-flex items-center gap-1">
              GMROI <InfoHint label="Calcul du GMROI">Marge brute annualisée / stock moyen de la période, sur la somme des articles (et non la moyenne des GMROI). {TEMPORALITY.turns}</InfoHint>
            </span>
          }
          value={totals ? formatRatio(totals.gmroi) : "—"}
          hint="DA de marge par an pour 1 DA de stock moyen"
        />
      )}
      <KpiTile
        icon={TriangleAlert}
        tone={totals?.items_with_alerts ? "warning" : "neutral"}
        label="Articles à traiter"
        value={totals ? totals.items_with_alerts : "—"}
        hint={totals ? `sur ${totals.items_sold} vendus` : undefined}
        onClick={onShowAlerts}
      />
    </section>
  );
}

/** Impacts financiers par nature : cinq montants séparés, jamais additionnés en un « gain potentiel ». */
function ImpactCategories({ data, onPick }: { data: ItemAnalyticsData; onPick: (category: ImpactCategory) => void }) {
  const summary = data.impact_summary;
  if (!summary) return null;
  const entries = IMPACT_CATEGORIES.filter((entry) => summary[entry.key]?.count > 0);
  if (!entries.length) return null;
  return (
    <section aria-label="Impacts financiers" className="rounded-xl border bg-card p-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <h2 className="t-micro text-muted-foreground">Impacts financiers par nature</h2>
        <InfoHint label="Lecture des impacts">
          Cinq natures d’impact distinctes : une perte constatée, un capital immobilisé et une marge future n’ont ni la même nature
          ni la même certitude. Leurs montants ne s’additionnent pas. Dans une même nature, un montant n’est compté qu’une fois
          (les lots à risque sont retirés du stock dormant ou excédentaire).
        </InfoHint>
      </div>
      <p className="t-meta text-muted-foreground">Ne pas additionner ces montants. ≈ = part estimée ou projetée.</p>
      <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5">
        {entries.map((entry) => {
          const value = summary[entry.key];
          const estimated = value.estimated_amount > 0;
          const fullyEstimated = estimated && Math.abs(value.estimated_amount - value.amount) < 0.5;
          return (
            <button
              key={entry.key}
              type="button"
              onClick={() => onPick(entry.key)}
              className="rounded-lg border border-hairline px-3 py-2 text-left transition-colors hover:border-brand-300 hover:bg-brand-50/50"
            >
              <p className="flex items-center justify-between gap-2 text-sm font-medium">
                {entry.label}
                <span className="t-meta text-muted-foreground">
                  {value.count} article{value.count > 1 ? "s" : ""}
                </span>
              </p>
              <p className="num text-lg font-semibold">
                {fullyEstimated ? "≈ " : ""}
                {formatMoney(value.amount)}
              </p>
              <p className="t-meta text-muted-foreground">
                {entry.hint} · {entry.nature}
              </p>
              {estimated && !fullyEstimated && (
                <p className="t-meta text-muted-foreground">dont ≈ {formatMoney(value.estimated_amount)} estimés</p>
              )}
              {value.unknown_count ? (
                <p className="t-meta text-muted-foreground">
                  {value.unknown_count} article{value.unknown_count > 1 ? "s" : ""} au montant non estimable
                </p>
              ) : null}
              {value.tiers.urgent > 0 && (
                <StatusBadge tone="danger" size="sm" className="mt-1">
                  {value.tiers.urgent} urgent{value.tiers.urgent > 1 ? "s" : ""}
                </StatusBadge>
              )}
            </button>
          );
        })}
      </div>
    </section>
  );
}
