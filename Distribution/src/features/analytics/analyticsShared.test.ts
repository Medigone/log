import { describe, expect, it } from "vitest";
import type { AnalyticsAlert, ItemAnalyticsRow } from "@/shared/api/analytics";
import {
  alertDetail,
  EMPTY_FILTERS,
  filterItems,
  formatDelta,
  formatAsOf,
  formatPercent,
  itemsCsv,
  marginIsEstimated,
  presetRange,
  primaryAction,
  priorityActions,
} from "@/features/analytics/analyticsShared";

function row(overrides: Partial<ItemAnalyticsRow>) {
  return { item_code: "A", item_name: "Article", brand: null, quadrant: null, abc: null, alerts: [], impact: 0, ...overrides } as ItemAnalyticsRow;
}

describe("analyticsShared", () => {
  it("formate taux et variations", () => {
    expect(formatPercent(0.1234)).toBe("12,3 %");
    expect(formatPercent(null)).toBe("—");
    expect(formatDelta(0.126)).toBe("+13 %");
    expect(formatDelta(-0.5)).toBe("-50 %");
    expect(formatDelta(null)).toBeNull();
  });

  it("calcule les périodes rapides", () => {
    const today = new Date(2026, 9, 5);
    expect(presetRange("30", today)).toEqual({ from: "2026-09-06", to: "2026-10-05" });
    expect(presetRange("year", today)).toEqual({ from: "2026-01-01", to: "2026-10-05" });
  });

  it("filtre par recherche, quadrant, classe et alerte", () => {
    const rows = [
      row({ item_code: "A", item_name: "Lait", quadrant: "star", abc: "A" }),
      row({ item_code: "B", item_name: "Savon", quadrant: "poids_mort", abc: "C", alerts: [{ code: "negative_margin", tone: "danger", impact: 10, value: null }] }),
      row({ item_code: "C", item_name: "Crème", alerts: [{ code: "estimated_cost", tone: "neutral", impact: 0, value: null }] }),
    ];
    expect(filterItems(rows, { ...EMPTY_FILTERS, search: "sav" }).map((r) => r.item_code)).toEqual(["B"]);
    expect(filterItems(rows, { ...EMPTY_FILTERS, quadrant: "star" }).map((r) => r.item_code)).toEqual(["A"]);
    expect(filterItems(rows, { ...EMPTY_FILTERS, abc: "C" }).map((r) => r.item_code)).toEqual(["B"]);
    expect(filterItems(rows, { ...EMPTY_FILTERS, alert: "any" }).map((r) => r.item_code)).toEqual(["B"]);
  });

  it("priorise par impact et propose l'action de l'alerte la plus coûteuse", () => {
    const rows = [
      row({ item_code: "A", impact: 100, alerts: [{ code: "discount", tone: "info", impact: 100, value: 0.15 }] }),
      row({ item_code: "B", impact: 900, alerts: [
        { code: "low_cover", tone: "warning", impact: 200, value: 3 },
        { code: "overstock", tone: "warning", impact: 700, value: 200 },
      ] }),
      row({ item_code: "C", quadrant: "pepite" }),
    ];
    expect(priorityActions(rows).map((r) => r.item_code)).toEqual(["B", "A"]);
    expect(primaryAction(rows[1])).toBe("Suspendre les achats et pousser les ventes");
    expect(primaryAction(rows[2])).toBe("Pousser : promo, commerciaux, Store");
    expect(alertDetail({ code: "dormant", tone: "danger", impact: 5000, value: null })).toMatch(/^Jamais vendu/);
  });

  it("explique les remises, les pertes estimées et la fiabilité des coûts", () => {
    expect(alertDetail({ code: "discount", tone: "info", impact: 1200, value: 0.12 })).toMatch(/^Remises commerciales : 12 % du tarif de la vente/);
    expect(alertDetail({ code: "negative_margin", tone: "danger", impact: 500, value: -0.1, estimated: true })).toMatch(
      /^≈ .*de perte estimée sur la période \(coûts en partie estimés\)$/,
    );
    expect(alertDetail({ code: "negative_margin", tone: "danger", impact: 500, value: -0.1 })).not.toMatch(/≈|estim/);
    expect(alertDetail({ code: "estimated_cost", tone: "warning", impact: 0, value: 0.6 })).toBe("Coût estimé au coût actuel sur 60 % du CA");
    expect(marginIsEstimated("high")).toBe(true);
    expect(marginIsEstimated("moderate")).toBe(true);
    expect(marginIsEstimated("historical")).toBe(false);
    expect(formatAsOf("2026-10-05 14:32:00")).toBe("05/10/2026 à 14:32");
  });

  it("exporte la fiabilité, les remises, le stock moyen et le stock actuel daté", () => {
    const csv = itemsCsv(
      [
        row({
          item_code: "A",
          cost_status: "moderate",
          cost_estimated_share: 0.25,
          discount_amount: 150,
          price_gap: 0.1,
          average_stock_value: 680,
          stock_value: 1100,
          gmroi: 2.5,
        } as Partial<ItemAnalyticsRow>),
      ],
      "2026-10-05 14:32:00",
    );
    const [header, line] = csv.split("\n");
    const columns = header.split(";");
    const cells = line.split(";");
    const cell = (label: string) => cells[columns.indexOf(label)];
    expect(cell("CA livré HT")).toBe("");
    expect(cell("Fiabilité des coûts")).toBe("Fiabilité modérée");
    expect(cell("Part du CA au coût estimé")).toBe("0,25");
    expect(cell("Remise accordée (DA)")).toBe("150");
    expect(cell("Écart au tarif actuel")).toBe("0,1");
    expect(cell("Stock moyen période (valeur)")).toBe("680");
    expect(cell("GMROI (stock moyen)")).toBe("2,5");
    expect(cell("Stock actuel au 05/10/2026 (valeur)")).toBe("1100");
  });

  it("classe par palier, puis fiabilité, puis montant", () => {
    const alert = (overrides: Partial<AnalyticsAlert>): AnalyticsAlert => ({
      code: "dormant",
      tone: "danger",
      impact: 0,
      value: null,
      confidence: "high",
      severity: "planned",
      ...overrides,
    });
    const rows = [
      row({ item_code: "BIG", impact: 90000, alerts: [alert({ impact: 90000 })] }),
      row({ item_code: "URG", impact: 300, alerts: [alert({ code: "expired", impact: 300, severity: "urgent" })] }),
      row({ item_code: "WEAK", impact: 50000, alerts: [alert({ code: "overstock", impact: 50000, confidence: "low" })] }),
      row({ item_code: "PRIO", impact: 100, alerts: [alert({ code: "negative_margin", impact: 100, severity: "priority" })] }),
    ];
    expect(priorityActions(rows).map((r) => r.item_code)).toEqual(["URG", "PRIO", "BIG", "WEAK"]);
    expect(primaryAction(rows[1])).toBe("Retirer les lots périmés de la vente et traiter la perte");
  });

  it("décrit les risques de stock sans les présenter comme certains", () => {
    expect(alertDetail({ code: "expiry", tone: "danger", impact: 1200, value: "2026-11-01", estimated: true, horizon_days: 12 })).toMatch(
      /^≈ 1\s200 DZD probablement invendus avant DLC \(première échéance dans 12 j\)$/,
    );
    expect(alertDetail({ code: "low_cover", tone: "warning", impact: 200, value: 5, estimated: true })).toMatch(/^Rupture prévue dans 6 j · ≈ .* de marge menacée \(retardée ou perdue\)$/);
    expect(alertDetail({ code: "expired", tone: "danger", impact: 400, value: 8 })).toMatch(/^8 u\. en lots périmés/);
  });

  it("filtre par nature d'impact", () => {
    const rows = [
      row({ item_code: "A", alerts: [{ code: "dormant", tone: "danger", impact: 10, value: null, impact_category: "tied_capital" }] }),
      row({ item_code: "B", alerts: [{ code: "expiry", tone: "danger", impact: 10, value: null, impact_category: "capital_at_risk" }] }),
    ];
    expect(filterItems(rows, { ...EMPTY_FILTERS, category: "capital_at_risk" }).map((r) => r.item_code)).toEqual(["B"]);
  });

  it("exporte un CSV séparé par des points-virgules", () => {
    const csv = itemsCsv([row({ item_code: "A", item_name: "Lait; 1er âge", margin: 12.5 } as Partial<ItemAnalyticsRow>)]);
    const [header, line] = csv.split("\n");
    expect(header.startsWith("Code;Article;")).toBe(true);
    expect(line).toContain('"Lait; 1er âge"');
    expect(line).toContain("12,5");
  });
});
