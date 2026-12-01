import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import type { ItemAnalyticsData, ItemAnalyticsRow } from "@/shared/api/analytics";
import { ItemAnalyticsPage } from "@/features/analytics/ItemAnalyticsPage";
import { chooseOption } from "@/test/chooseOption";

function item(overrides: Partial<ItemAnalyticsRow>): ItemAnalyticsRow {
  return {
    item_code: "ART",
    item_name: "Article",
    item_group: "Laits infantiles",
    brand: null,
    stock_uom: "N°",
    disabled: false,
    qty: 0,
    revenue: 0,
    cost: 0,
    margin: 0,
    margin_rate: null,
    markup: null,
    cost_estimated: false,
    cost_estimated_lines: 0,
    cost_estimated_share: null,
    cost_estimated_amount: 0,
    cost_estimated_revenue: 0,
    cost_coverage: null,
    cost_status: null,
    gross_revenue: 0,
    customers: 0,
    deliveries: 0,
    avg_price: null,
    list_price: null,
    buying_price: null,
    unit_cost: null,
    list_amount: 0,
    discount: null,
    discount_amount: 0,
    promo_discount_amount: 0,
    commercial_discount_amount: 0,
    commercial_discount: null,
    discount_coverage: null,
    price_gap: null,
    stock_qty: 0,
    stock_value: 0,
    average_stock_value: null,
    average_stock_qty: null,
    stock_history_available: false,
    cover_days: null,
    rotation: null,
    gmroi: null,
    last_sale: null,
    days_since_last_sale: null,
    expiring_qty: 0,
    expiring_value: 0,
    next_expiry: null,
    prev_revenue: 0,
    prev_margin: 0,
    revenue_delta: null,
    margin_delta: null,
    margin_share: null,
    abc: null,
    quadrant: null,
    alerts: [],
    impact: 0,
    ...overrides,
  };
}

const mocks = vi.hoisted(() => ({
  useItemAnalytics: vi.fn(),
  useCustomerAnalytics: vi.fn(),
  useItemAnalyticsDetail: vi.fn(),
}));

vi.mock("@/shared/api/analytics", () => mocks);

const star = item({
  item_code: "LAIT-1",
  item_name: "Lait 1er âge",
  qty: 120,
  revenue: 144000,
  cost: 108000,
  margin: 36000,
  margin_rate: 0.25,
  markup: 0.3333,
  margin_share: 0.9,
  abc: "A",
  quadrant: "star",
  cost_status: "historical",
  stock_qty: 30,
  stock_value: 27000,
  average_stock_value: 24000,
  stock_history_available: true,
  cover_days: 22.5,
  rotation: 16.2,
  gmroi: 5.4,
  revenue_delta: 0.2,
});
const dormant = item({
  item_code: "CREME-9",
  item_name: "Crème solaire",
  stock_qty: 40,
  stock_value: 52000,
  alerts: [{ code: "dormant", tone: "danger", impact: 52000, value: 140 }],
  impact: 52000,
});
const loss = item({
  item_code: "SAVON-3",
  item_name: "Savon doux",
  qty: 50,
  revenue: 4000,
  cost: 5000,
  margin: -1000,
  margin_rate: -0.25,
  abc: "C",
  quadrant: "poids_mort",
  cost_status: "partial",
  cost_estimated: true,
  cost_estimated_lines: 2,
  cost_estimated_share: 0.25,
  cost_estimated_amount: 1250,
  cost_coverage: 0.75,
  stock_history_available: true,
  average_stock_value: 1500,
  stock_qty: 10,
  stock_value: 1000,
  cover_days: 18,
  alerts: [
    { code: "negative_margin", tone: "danger", impact: 1000, value: -0.25, estimated: true },
    { code: "estimated_cost", tone: "neutral", impact: 0, value: 0.25 },
  ],
  impact: 1000,
});

const data: ItemAnalyticsData = {
  period: { from_date: "2026-07-08", to_date: "2026-10-05", days: 90 },
  previous_period: { from_date: "2026-04-09", to_date: "2026-07-07" },
  customer: null,
  thresholds: {
    dormant_days: 90,
    low_cover_days: 7,
    overstock_days: 120,
    expiry_days: 30,
    matrix: { margin_rate: 0.1, cover_days: 20 },
  },
  stock: { as_of: "2026-10-05 14:32:00", valuation_pending: false },
  totals: {
    revenue: 148000,
    cost: 113000,
    margin: 35000,
    margin_rate: 0.2365,
    markup: 0.31,
    stock_value: 80000,
    average_stock_value: 25500,
    rotation: 17.97,
    gmroi: 5.57,
    items_without_stock_history: 0,
    cost_quality: {
      estimated_lines: 2,
      estimated_items: 1,
      estimated_share: 0.027,
      estimated_amount: 1250,
      coverage: 0.973,
      status: "partial",
      insufficient_items: 0,
    },
    discount_amount: 0,
    commercial_discount_amount: 0,
    promo_discount_amount: 0,
    discount: null,
    prev_revenue: 120000,
    prev_margin: 30000,
    revenue_delta: 0.2333,
    margin_delta: 0.1667,
    items_sold: 2,
    items_in_stock: 3,
    items_with_alerts: 2,
  },
  opportunities: {
    dormant: { amount: 52000, count: 1 },
    overstock: { amount: 0, count: 0 },
    expiry: { amount: 0, count: 0 },
    negative_margin: { amount: 1000, count: 1 },
    discount: { amount: 0, count: 0 },
    price_below_cost: { amount: 0, count: 0 },
    low_cover: { amount: 0, count: 0 },
  },
  quadrants: {
    star: { count: 1, revenue: 144000, margin: 36000, stock_value: 27000 },
    locomotive: { count: 0, revenue: 0, margin: 0, stock_value: 0 },
    pepite: { count: 0, revenue: 0, margin: 0, stock_value: 0 },
    poids_mort: { count: 1, revenue: 4000, margin: -1000, stock_value: 1000 },
  },
  items: [star, loss, dormant],
  filters: { item_groups: ["Laits infantiles"], brands: [], customers: [{ value: "CLI-1", label: "Pharmacie Centrale" }] },
};

function renderPage() {
  return render(
    <MemoryRouter>
      <ItemAnalyticsPage />
    </MemoryRouter>,
  );
}

describe("ItemAnalyticsPage", () => {
  beforeEach(() => {
    mocks.useItemAnalytics.mockReset().mockReturnValue({ data: { message: data }, error: undefined, isLoading: false, isValidating: false, mutate: vi.fn() });
    mocks.useCustomerAnalytics.mockReset().mockReturnValue({
      data: {
        message: {
          period: data.period,
          previous_period: data.previous_period,
          totals: { customers: 1, revenue: 148000, margin: 35000, margin_rate: 0.2365, losing_customers: 0 },
          customers: [
            {
              customer: "CLI-1",
              customer_name: "Pharmacie Centrale",
              revenue: 148000,
              cost: 113000,
              margin: 35000,
              margin_rate: 0.2365,
              cost_estimated: false,
              margin_share: 1,
              abc: "A",
              items: 2,
              deliveries: 6,
              avg_basket: 24667,
              last_purchase: "2026-10-01",
              days_since_last_purchase: 4,
              prev_revenue: 0,
              prev_margin: 0,
              revenue_delta: null,
              margin_delta: null,
              top_items: [{ item_code: "LAIT-1", item_name: "Lait 1er âge", revenue: 144000, margin: 36000 }],
            },
          ],
        },
      },
      error: undefined,
      isLoading: false,
    });
    mocks.useItemAnalyticsDetail.mockReset().mockReturnValue({ data: undefined, error: undefined, isLoading: true });
  });

  it("affiche les indicateurs, les gisements de profit et les actions prioritaires", () => {
    renderPage();
    const kpis = screen.getByRole("region", { name: "Indicateurs de rentabilité" });
    expect(within(kpis).getByText("Marge brute")).toBeInTheDocument();
    expect(within(kpis).getByText("+23 %")).toBeInTheDocument();
    const opportunities = screen.getByRole("region", { name: "Gisements de profit" });
    expect(within(opportunities).getByText("Stock dormant")).toBeInTheDocument();
    expect(within(opportunities).queryByText("Surstock")).not.toBeInTheDocument();
    const actions = screen.getByText("Actions prioritaires").closest("[data-slot=card]") as HTMLElement;
    const ranked = within(actions).getAllByRole("listitem");
    expect(ranked[0]).toHaveTextContent("Crème solaire");
    expect(ranked[0]).toHaveTextContent("140 j sans vente");
    expect(ranked[1]).toHaveTextContent("Savon doux");
  });

  it("filtre les articles depuis un quadrant ou un gisement", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: /Poids morts/ }));
    const table = screen.getByRole("table", { name: "Analyse par article" });
    expect(within(table).getByText("Savon doux")).toBeInTheDocument();
    expect(within(table).queryByText("Lait 1er âge")).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Décisions" }));
    await user.click(within(screen.getByRole("region", { name: "Gisements de profit" })).getByRole("button", { name: /Stock dormant/ }));
    const filtered = screen.getByRole("table", { name: "Analyse par article" });
    expect(within(filtered).getByText("Crème solaire")).toBeInTheDocument();
    expect(within(filtered).queryByText("Savon doux")).not.toBeInTheDocument();
  });

  it("agrandit la matrice marge × rotation dans une fenêtre", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: /Agrandir/ }));
    const dialog = screen.getByRole("dialog", { name: "Matrice marge × rotation" });
    expect(within(dialog).getByRole("img", { name: /Nuage des articles/ })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("ouvre la fiche d'un article en fenêtre depuis les actions prioritaires", async () => {
    const user = userEvent.setup();
    renderPage();
    const actions = screen.getByText("Actions prioritaires").closest("[data-slot=card]") as HTMLElement;
    await user.click(within(actions).getByRole("button", { name: /Savon doux/ }));
    const dialog = screen.getByRole("dialog", { name: "Savon doux" });
    expect(within(dialog).getByText("Corriger le prix de vente ou le prix d’achat")).toBeInTheDocument();
    expect(mocks.useItemAnalyticsDetail).toHaveBeenCalledWith("SAVON-3", expect.any(String), expect.any(String));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Articles", selected: true })).toBeInTheDocument();
  });

  it("passe d'un client à l'analyse de ses articles", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("tab", { name: "Clients" }));
    const table = screen.getByRole("table", { name: "Analyse par client" });
    await user.click(within(table).getByText("Pharmacie Centrale"));
    await user.click(screen.getByRole("button", { name: /Analyser ses articles/ }));
    expect(mocks.useItemAnalytics).toHaveBeenLastCalledWith(expect.objectContaining({ customer: "CLI-1" }));
    expect(screen.getByText(/Analyse limitée aux ventes à/)).toHaveTextContent("Pharmacie Centrale");
  });

  it("recharge sur une nouvelle période et un groupe", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "30 j" }));
    const last = mocks.useItemAnalytics.mock.lastCall?.[0];
    expect(last.fromDate < last.toDate).toBe(true);
    await chooseOption(user, screen.getByRole("combobox", { name: "Groupe" }), "Laits infantiles");
    expect(mocks.useItemAnalytics).toHaveBeenLastCalledWith(expect.objectContaining({ itemGroup: "Laits infantiles" }));
  });
  it("distingue la performance de la période et la situation actuelle du stock", () => {
    renderPage();
    const scope = screen.getByRole("region", { name: "Périmètre des données" });
    expect(scope).toHaveTextContent("Performance du 08/07/2026 au 05/10/2026");
    expect(scope).toHaveTextContent("Stock et alertes : situation au 05/10/2026 à 14:32");
    const kpis = screen.getByRole("region", { name: "Indicateurs de rentabilité" });
    expect(within(kpis).getByText("CA livré HT")).toBeInTheDocument();
    expect(within(kpis).getByText("Stock actuel")).toBeInTheDocument();
    expect(within(kpis).getByText(/Stock moyen 25/)).toBeInTheDocument();
    expect(within(kpis).getByRole("button", { name: "Calcul du GMROI" })).toBeInTheDocument();
  });

  it("signale les coûts estimés au niveau global, dans le tableau et dans la fiche", async () => {
    const user = userEvent.setup();
    renderPage();
    const quality = screen.getByRole("list", { name: "Fiabilité des données" });
    expect(quality).toHaveTextContent("2,7 % du CA livré a un coût estimé");
    const kpis = screen.getByRole("region", { name: "Indicateurs de rentabilité" });
    expect(within(kpis).getByText(/≈ 35/)).toBeInTheDocument();
    expect(within(kpis).getByText(/Coûts estimés/)).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Articles" }));
    const table = screen.getByRole("table", { name: "Analyse par article" });
    const savon = within(table).getByText("Savon doux").closest("tr") as HTMLElement;
    expect(savon).toHaveTextContent("≈");
    await user.click(within(table).getByText("Savon doux"));
    const dialog = screen.getByRole("dialog", { name: "Savon doux" });
    const panel = within(dialog).getByRole("region", { name: "Fiabilité des coûts" });
    expect(panel).toHaveTextContent("Coûts estimés");
    expect(panel).toHaveTextContent("25 %");
    expect(within(dialog).getByText(/perdus sur la période \(coûts en partie estimés\)/)).toBeInTheDocument();
  });

  it("indique les données de stock indisponibles et la revalorisation en attente", () => {
    mocks.useItemAnalytics.mockReturnValue({
      data: {
        message: {
          ...data,
          stock: { ...data.stock, valuation_pending: true },
          totals: { ...data.totals, items_without_stock_history: 1, cost_quality: { ...data.totals.cost_quality, status: "historical", estimated_items: 0 } },
          items: [{ ...star, stock_history_available: false, rotation: null, gmroi: null }, loss, dormant],
        },
      },
      error: undefined,
      isLoading: false,
      isValidating: false,
      mutate: vi.fn(),
    });
    renderPage();
    const quality = screen.getByRole("list", { name: "Fiabilité des données" });
    expect(quality).toHaveTextContent("1 article vendu sans historique de stock cohérent");
    expect(quality).toHaveTextContent("revalorisation du stock est en attente");
  });

  it("masque rotation, GMROI, couverture et matrice sous filtre client", async () => {
    mocks.useItemAnalytics.mockReturnValue({
      data: {
        message: {
          ...data,
          customer: "CLI-1",
          thresholds: { ...data.thresholds, matrix: { margin_rate: null, cover_days: null } },
          totals: { ...data.totals, rotation: null, gmroi: null, average_stock_value: null },
          items: [{ ...star, quadrant: null, rotation: null, gmroi: null, cover_days: null }, loss],
        },
      },
      error: undefined,
      isLoading: false,
      isValidating: false,
      mutate: vi.fn(),
    });
    const user = userEvent.setup();
    renderPage();
    const kpis = screen.getByRole("region", { name: "Indicateurs de rentabilité" });
    expect(within(kpis).queryByText("GMROI")).not.toBeInTheDocument();
    expect(within(kpis).queryByText("Rotation annuelle")).not.toBeInTheDocument();
    expect(within(kpis).getByText("Stock global (indicatif)")).toBeInTheDocument();
    expect(screen.getByText(/Non disponible pour un seul client/)).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /Nuage des articles/ })).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Articles" }));
    const table = screen.getByRole("table", { name: "Analyse par article" });
    expect(within(table).getByText("Stock global")).toBeInTheDocument();
    expect(within(table).queryByText("Rotation · GMROI")).not.toBeInTheDocument();
    expect(within(table).queryByText(/de couverture/)).not.toBeInTheDocument();
  });

  it("affiche les remises accordées séparément de l'écart au tarif actuel", async () => {
    const repriced = {
      ...star,
      list_price: 1300,
      price_gap: 0.077,
      list_amount: 150000,
      discount: 0.04,
      discount_amount: 6000,
      commercial_discount_amount: 4000,
      promo_discount_amount: 2000,
      discount_coverage: 1,
    };
    mocks.useItemAnalytics.mockReturnValue({
      data: { message: { ...data, items: [repriced, loss, dormant] } },
      error: undefined,
      isLoading: false,
      isValidating: false,
      mutate: vi.fn(),
    });
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("tab", { name: "Articles" }));
    await user.click(within(screen.getByRole("table", { name: "Analyse par article" })).getByText("Lait 1er âge"));
    const prices = within(screen.getByRole("dialog", { name: "Lait 1er âge" })).getByRole("region", { name: "Prix et marge" });
    expect(prices).toHaveTextContent(/Remise accordée \(tarif de la vente\)4 %/);
    expect(prices).toHaveTextContent(/dont remises commerciales4\s000/);
    expect(prices).toHaveTextContent(/Écart du prix moyen au tarif actuel7,7 %/);
    expect(prices).toHaveTextContent("ce n’est pas une remise accordée");
  });

  it("affiche les états de chargement et d'erreur", () => {
    mocks.useItemAnalytics.mockReturnValue({ data: undefined, error: { message: "Accès refusé" }, isLoading: false, isValidating: false, mutate: vi.fn() });
    renderPage();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Périmètre des données" })).not.toBeInTheDocument();
  });
});
