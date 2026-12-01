import unittest
from unittest.mock import MagicMock, patch

import frappe

from log.api.distribution import MANAGER_ROLES
from log.item_analytics_ops import _by_item, _period, get_item_analytics
from log.services import item_analytics as ia

TODAY = "2026-10-05"


def _raise_throw(msg, *args, **kwargs):
	raise Exception(str(msg))


def _metrics(sales=None, stock=None, **kwargs):
	item = {"name": "ART", "item_name": "Article", "valuation_rate": kwargs.pop("valuation_rate", 0)}
	kwargs.setdefault("days", 30)
	kwargs.setdefault("today", TODAY)
	return ia.item_metrics(item, sales, stock, **kwargs)


class TestPeriod(unittest.TestCase):
	def test_previous_period_has_same_length_and_ends_the_day_before(self):
		self.assertEqual(ia.previous_period("2026-07-01", "2026-09-28"), ("2026-04-02", "2026-06-30"))
		self.assertEqual(ia.period_days("2026-07-01", "2026-07-01"), 1)

	@patch("log.item_analytics_ops.frappe.throw", side_effect=_raise_throw)
	def test_period_bounds(self, _throw):
		self.assertEqual(_period("2026-07-01", "2026-09-28"), ("2026-07-01", "2026-09-28"))
		with self.assertRaises(Exception):
			_period("2026-09-28", "2026-07-01")
		with self.assertRaises(Exception) as raised:
			_period("2023-01-01", "2026-09-28")
		self.assertIn("deux ans", str(raised.exception))


class TestCost(unittest.TestCase):
	def test_unit_cost_fallbacks(self):
		self.assertEqual(ia.unit_cost(10, 500, 40, 30), 50)
		self.assertEqual(ia.unit_cost(0, 0, 40, 30), 40)
		self.assertEqual(ia.unit_cost(0, 0, 0, 30), 30)

	def test_lines_without_valuation_use_current_cost(self):
		self.assertEqual(ia.sales_cost(100, 0, 9), (100, False))
		self.assertEqual(ia.sales_cost(100, 5, 9), (145, True))


class TestItemMetrics(unittest.TestCase):
	def test_margin_rotation_cover_and_price_gap(self):
		row = _metrics(
			{
				"qty": 30,
				"revenue": 3000,
				"known_cost": 2400,
				"unknown_qty": 0,
				"customers": 3,
				"deliveries": 4,
				"lines": 4,
				"gross_revenue": 3000,
			},
			{"qty": 60, "value": 4800},
			last_sale="2026-10-01",
			previous={"revenue": 2000, "known_cost": 1600},
			list_price=120,
			stock_history={"average_stock_value": 3000, "stock_history_available": True},
		)
		self.assertEqual(row["margin"], 600)
		self.assertEqual(row["margin_rate"], 0.2)
		self.assertEqual(row["markup"], 0.25)
		self.assertEqual(row["cover_days"], 60)
		# Rotation et GMROI sur le stock moyen de la période, pas sur le stock actuel (4 800).
		self.assertEqual(row["rotation"], round(2400 * 365 / 30 / 3000, 2))
		self.assertEqual(row["gmroi"], round(600 * 365 / 30 / 3000, 2))
		self.assertEqual(row["average_stock_value"], 3000)
		# Écart au tarif actuel : indicateur distinct, ce n'est pas une remise accordée.
		self.assertEqual(row["price_gap"], round(1 - 100 / 120, 4))
		self.assertIsNone(row["discount"])
		self.assertEqual(row["cost_status"], "historical")
		self.assertEqual(row["days_since_last_sale"], 4)
		self.assertEqual(row["revenue_delta"], 0.5)
		self.assertEqual(row["margin_delta"], 0.5)

	def test_turns_are_unavailable_without_stock_history(self):
		sales = {"qty": 30, "revenue": 3000, "known_cost": 2400, "lines": 1, "gross_revenue": 3000}
		row = _metrics(sales, {"qty": 60, "value": 4800})
		self.assertIsNone(row["rotation"])
		self.assertIsNone(row["gmroi"])
		self.assertFalse(row["stock_history_available"])
		zero = _metrics(
			sales, None, stock_history={"average_stock_value": 0, "stock_history_available": True}
		)
		self.assertIsNone(zero["gmroi"])

	def test_customer_scope_hides_stock_ratios(self):
		row = _metrics(
			{"qty": 30, "revenue": 3000, "known_cost": 2400, "lines": 1, "gross_revenue": 3000},
			{"qty": 60, "value": 4800},
			stock_history={"average_stock_value": 3000, "stock_history_available": True},
			customer_scope=True,
		)
		self.assertIsNone(row["rotation"])
		self.assertIsNone(row["gmroi"])
		self.assertIsNone(row["cover_days"])
		self.assertIsNone(row["average_stock_value"])
		# Le stock global reste disponible, à titre informatif.
		self.assertEqual(row["stock_value"], 4800)
		self.assertEqual(row["margin"], 600)

	def test_returns_reduce_sales_and_estimated_cost_is_flagged(self):
		row = _metrics({"qty": -2, "revenue": -200, "known_cost": -150, "unknown_qty": 0})
		self.assertEqual(row["margin"], -50)
		self.assertIsNone(row["margin_rate"])
		estimated = _metrics({"qty": 5, "revenue": 500, "known_cost": 0, "unknown_qty": 5}, valuation_rate=60)
		self.assertTrue(estimated["cost_estimated"])
		self.assertEqual(estimated["cost"], 300)

	def test_no_sales_means_no_cover(self):
		row = _metrics(None, {"qty": 10, "value": 100})
		self.assertIsNone(row["cover_days"])
		self.assertEqual(row["stock_value"], 100)
		self.assertEqual(row["prev_revenue"], 0)


class TestAbc(unittest.TestCase):
	def test_classes_by_cumulative_share(self):
		classes = ia.abc_classes({"a": 70, "b": 15, "c": 10, "d": 5, "e": 0, "f": -20})
		self.assertEqual(classes, {"a": "A", "b": "A", "c": "B", "d": "C", "e": "C", "f": "C"})

	def test_single_item_is_a(self):
		self.assertEqual(ia.abc_classes({"x": 10}), {"x": "A"})


class TestMatrix(unittest.TestCase):
	def test_quadrants_split_on_medians(self):
		rows = [
			{"item_code": "star", "qty": 1, "revenue": 100, "margin_rate": 0.4, "cover_days": 5},
			{"item_code": "loco", "qty": 1, "revenue": 100, "margin_rate": 0.1, "cover_days": 0},
			{"item_code": "pepite", "qty": 1, "revenue": 100, "margin_rate": 0.3, "cover_days": 90},
			{"item_code": "mort", "qty": 1, "revenue": 100, "margin_rate": 0.05, "cover_days": 200},
			{"item_code": "unsold", "qty": 0, "revenue": 0, "margin_rate": None, "cover_days": None},
		]
		thresholds = ia.matrix_thresholds(rows)
		self.assertEqual(thresholds, {"margin_rate": 0.2, "cover_days": 47.5})
		self.assertEqual(
			{row["item_code"]: ia.quadrant(row, thresholds) for row in rows},
			{
				"star": "star",
				"loco": "locomotive",
				"pepite": "pepite",
				"mort": "poids_mort",
				"unsold": None,
			},
		)


class TestAlerts(unittest.TestCase):
	def codes(self, row, **kwargs):
		return [alert["code"] for alert in ia.item_alerts(row, days=30, **kwargs)]

	def test_dormant_stock_is_valued(self):
		row = _metrics(None, {"qty": 10, "value": 500}, last_sale="2026-05-01")
		alerts = ia.item_alerts(row, days=30)
		self.assertEqual([a["code"] for a in alerts], ["dormant"])
		self.assertEqual(alerts[0]["impact"], 500)

	def test_low_cover_and_overstock(self):
		fast = _metrics(
			{"qty": 300, "revenue": 3000, "known_cost": 2000}, {"qty": 20, "value": 100}, last_sale=TODAY
		)
		self.assertEqual(self.codes(fast), ["low_cover"])
		slow = _metrics(
			{"qty": 3, "revenue": 300, "known_cost": 200}, {"qty": 600, "value": 6000}, last_sale=TODAY
		)
		alerts = ia.item_alerts(slow, days=30)
		self.assertEqual([a["code"] for a in alerts], ["overstock"])
		self.assertEqual(alerts[0]["impact"], round(6000 * (1 - 120 / 6000), 2))

	def test_negative_margin_price_below_cost_and_discount(self):
		row = _metrics(
			{"qty": 10, "revenue": 800, "known_cost": 1000},
			{"qty": 20, "value": 2000},
			last_sale=TODAY,
			list_price=85,
		)
		self.assertEqual(self.codes(row), ["negative_margin", "price_below_cost"])
		discounted = _metrics(
			{"qty": 10, "revenue": 850, "known_cost": 500, "list_amount": 1000, "priced_revenue": 850},
			last_sale=TODAY,
		)
		self.assertIn("discount", self.codes(discounted))
		# Un tarif relevé depuis la vente n'est pas une remise : aucune alerte sans remise historique.
		repriced = _metrics(
			{"qty": 10, "revenue": 850, "known_cost": 500, "list_amount": 850, "priced_revenue": 850},
			list_price=100,
			last_sale=TODAY,
		)
		self.assertNotIn("discount", self.codes(repriced))
		self.assertEqual(repriced["price_gap"], 0.15)

	def test_stock_alerts_can_be_disabled_for_customer_scope(self):
		row = _metrics(None, {"qty": 10, "value": 500})
		self.assertEqual(self.codes(row, stock_alerts=False), [])

	def test_opportunities_sum_impacts(self):
		rows = [
			_metrics(None, {"qty": 10, "value": 500}),
			_metrics(None, {"qty": 4, "value": 300}),
		]
		ia.finalize_items(rows, days=30)
		opportunities = ia.profit_opportunities(rows)
		self.assertEqual(opportunities["dormant"], {"amount": 800, "count": 2})
		self.assertEqual(ia.totals(rows, days=30)["items_with_alerts"], 2)


class TestCustomers(unittest.TestCase):
	def test_customer_metrics_and_abc(self):
		lines = [
			{"item_code": "A", "item_name": "A", "qty": 2, "revenue": 1000, "cost": 600, "margin": 400},
			{"item_code": "B", "item_name": "B", "qty": 1, "revenue": 200, "cost": 250, "margin": -50},
		]
		row = ia.customer_metrics(
			{"name": "C1", "customer_name": "Client 1"},
			lines,
			today=TODAY,
			previous={"revenue": 600, "margin": 300},
			deliveries=3,
			last_purchase="2026-10-01",
		)
		self.assertEqual(row["margin"], 350)
		self.assertEqual(row["avg_basket"], 400)
		self.assertEqual(row["revenue_delta"], 1)
		self.assertEqual([item["item_code"] for item in row["top_items"]], ["A", "B"])
		rows = [row, {**row, "customer": "C2", "margin": -10}]
		ia.finalize_customers(rows)
		self.assertEqual((rows[0]["abc"], rows[0]["margin_share"]), ("A", 1))
		self.assertEqual((rows[1]["abc"], rows[1]["margin_share"]), ("C", None))


class TestAggregation(unittest.TestCase):
	def test_by_item_sums_customers_with_positive_qty(self):
		rows = [
			frappe._dict(item_code="A", qty=5, revenue=50, known_cost=30, unknown_qty=0, deliveries=2),
			frappe._dict(item_code="A", qty=-1, revenue=-10, known_cost=-6, unknown_qty=0, deliveries=0),
			frappe._dict(item_code="B", qty=1, revenue=10, known_cost=0, unknown_qty=1, deliveries=1),
		]
		result = _by_item(rows)
		self.assertEqual(result["A"]["qty"], 4)
		self.assertEqual(result["A"]["customers"], 1)
		self.assertEqual(result["B"]["unknown_qty"], 1)


class TestRoles(unittest.TestCase):
	def test_only_managers(self):
		self.assertEqual(MANAGER_ROLES, {"Responsable", "System Manager"})

	@patch("log.api.distribution.frappe.throw", side_effect=frappe.PermissionError)
	@patch("log.api.distribution._roles", return_value={"Commercial"})
	def test_commercial_is_refused(self, _roles, _throw):
		with self.assertRaises(frappe.PermissionError):
			get_item_analytics()


class TestStockAverage(unittest.TestCase):
	def test_constant_stock_without_movement_uses_opening_stock(self):
		result = ia.stock_average({"qty": 10, "value": 1000}, None, days=30)
		self.assertEqual(result["average_stock_value"], 1000)
		self.assertEqual(result["average_stock_qty"], 10)
		self.assertEqual(result["opening_stock_value"], 1000)
		self.assertTrue(result["stock_history_available"])

	def test_time_weighted_average_with_several_movements(self):
		# Période du 1er au 10/09 : entrée de 1 000 le 03/09, sortie de 400 le 08/09, entrée de 500 le 20/09.
		# Valeurs fin de journée : 0, 0, 1000 x5, 600 x3 → moyenne 680 ; stock actuel 1 100.
		movements = {
			"value_since": 1100,
			"qty_since": 11,
			"value_after": 500,
			"qty_after": 5,
			"value_weight": 1000 * 2 - 400 * 7 + 500 * 10,
			"qty_weight": 10 * 2 - 4 * 7 + 5 * 10,
		}
		result = ia.stock_average({"qty": 11, "value": 1100}, movements, days=10)
		self.assertEqual(result["average_stock_value"], 680)
		self.assertEqual(result["average_stock_qty"], 6.8)
		self.assertEqual(result["opening_stock_value"], 0)
		self.assertEqual(result["closing_stock_value"], 600)

	def test_zero_average_stock(self):
		result = ia.stock_average(None, None, days=30)
		self.assertEqual(result["average_stock_value"], 0)
		self.assertTrue(result["stock_history_available"])

	def test_inconsistent_history_is_not_presented_as_exact(self):
		# Le Bin dit 0 alors que le Stock Ledger cumule +500 : le stock d'ouverture serait négatif.
		result = ia.stock_average({"qty": 0, "value": 0}, {"value_since": 500, "value_weight": 0}, days=30)
		self.assertFalse(result["stock_history_available"])
		self.assertIsNone(result["average_stock_value"])

	def test_movement_query_is_a_single_aggregate(self):
		db = MagicMock()
		db.sql.return_value = []
		with patch.object(frappe.local, "db", db, create=True):
			from log.item_analytics_ops import _stock_movements

			_stock_movements("CO", "2026-09-01", "2026-09-10")
		self.assertEqual(db.sql.call_count, 1)
		query, values = db.sql.call_args.args
		self.assertIn("is_cancelled = 0", query)
		self.assertIn("group by sle.item_code", query)
		self.assertEqual(values["days"], 10)


class TestCostQuality(unittest.TestCase):
	def test_historical_costs(self):
		quality = ia.cost_quality({"lines": 3, "unknown_lines": 0, "gross_revenue": 900}, 10)
		self.assertEqual(quality["cost_status"], "historical")
		self.assertEqual(quality["cost_coverage"], 1)

	def test_partially_estimated_costs(self):
		quality = ia.cost_quality(
			{"lines": 4, "unknown_lines": 1, "unknown_qty": 2, "gross_revenue": 1000, "unknown_revenue": 200},
			30,
		)
		self.assertEqual(quality["cost_status"], "partial")
		self.assertEqual(quality["cost_estimated_share"], 0.2)
		self.assertEqual(quality["cost_estimated_amount"], 60)
		self.assertEqual(quality["cost_coverage"], 0.8)

	def test_insufficient_data(self):
		mostly = {
			"lines": 2,
			"unknown_lines": 2,
			"unknown_qty": 5,
			"gross_revenue": 100,
			"unknown_revenue": 100,
		}
		self.assertEqual(ia.cost_quality(mostly, 10)["cost_status"], "insufficient")
		no_cost = {
			"lines": 4,
			"unknown_lines": 1,
			"unknown_qty": 1,
			"gross_revenue": 100,
			"unknown_revenue": 5,
		}
		self.assertEqual(ia.cost_quality(no_cost, 0)["cost_status"], "insufficient")
		self.assertIsNone(ia.cost_quality(None, 10)["cost_status"])

	def test_sale_and_return_without_cost_stay_estimated(self):
		# Vente de 5 puis retour de 5, tous deux sans coût : la quantité nette s'annule, pas l'estimation.
		cost, estimated = ia.sales_cost(0, 0, 9, unknown_lines=2)
		self.assertEqual(cost, 0)
		self.assertTrue(estimated)
		row = _metrics(
			{
				"qty": 0,
				"revenue": 0,
				"known_cost": 0,
				"unknown_qty": 0,
				"unknown_lines": 2,
				"lines": 2,
				"gross_revenue": 1000,
				"unknown_revenue": 1000,
			},
			valuation_rate=60,
		)
		self.assertTrue(row["cost_estimated"])
		self.assertEqual(row["cost_estimated_lines"], 2)

	def test_insufficient_margin_does_not_raise_a_loss_alert(self):
		sales = {
			"qty": 10,
			"revenue": 800,
			"known_cost": 0,
			"unknown_qty": 10,
			"unknown_lines": 3,
			"lines": 3,
			"gross_revenue": 800,
			"unknown_revenue": 800,
		}
		row = _metrics(sales, valuation_rate=100, last_sale=TODAY)
		codes = [alert["code"] for alert in ia.item_alerts(row, days=30)]
		self.assertEqual(row["cost_status"], "insufficient")
		self.assertNotIn("negative_margin", codes)
		self.assertIn("estimated_cost", codes)

	def test_partial_margin_loss_alert_is_flagged_estimated(self):
		sales = {
			"qty": 10,
			"revenue": 800,
			"known_cost": 900,
			"unknown_qty": 1,
			"unknown_lines": 1,
			"lines": 5,
			"gross_revenue": 800,
			"unknown_revenue": 80,
		}
		row = _metrics(sales, valuation_rate=100, last_sale=TODAY)
		alert = next(a for a in ia.item_alerts(row, days=30) if a["code"] == "negative_margin")
		self.assertTrue(alert["estimated"])


class TestDiscounts(unittest.TestCase):
	def test_historical_discount_splits_promotions(self):
		metrics = ia.discount_metrics(
			{"revenue": 950, "list_amount": 1000, "priced_revenue": 850, "promo_discount": 50}
		)
		self.assertEqual(metrics["discount_amount"], 150)
		self.assertEqual(metrics["discount"], 0.15)
		self.assertEqual(metrics["promo_discount_amount"], 50)
		self.assertEqual(metrics["commercial_discount_amount"], 100)
		self.assertEqual(metrics["commercial_discount"], 0.1)
		self.assertEqual(metrics["discount_coverage"], round(850 / 950, 4))

	def test_no_recorded_list_price_means_unknown_discount(self):
		metrics = ia.discount_metrics({"revenue": 500, "list_amount": 0, "priced_revenue": 0})
		self.assertIsNone(metrics["discount"])
		self.assertEqual(metrics["discount_amount"], 0)

	def test_promotion_alone_does_not_raise_discount_alert(self):
		row = _metrics(
			{
				"qty": 10,
				"revenue": 700,
				"known_cost": 400,
				"list_amount": 1000,
				"priced_revenue": 700,
				"promo_discount": 300,
			},
			last_sale=TODAY,
		)
		self.assertEqual(row["discount"], 0.3)
		self.assertNotIn("discount", [alert["code"] for alert in ia.item_alerts(row, days=30)])


class TestTotals(unittest.TestCase):
	def _row(self, margin, cost, average, available=True, **extra):
		return {
			"revenue": margin + cost,
			"cost": cost,
			"margin": margin,
			"qty": 1,
			"stock_value": 0,
			"average_stock_value": average,
			"stock_history_available": available,
			**extra,
		}

	def test_global_gmroi_is_a_ratio_of_sums(self):
		rows = [self._row(100, 300, 1000), self._row(900, 100, 100)]
		result = ia.totals(rows, days=365)
		# Σ marges / Σ stocks moyens = 1 000 / 1 100, et non la moyenne de 0,1 et 9.
		self.assertEqual(result["gmroi"], round(1000 / 1100, 2))
		self.assertEqual(result["rotation"], round(400 / 1100, 2))
		self.assertEqual(result["average_stock_value"], 1100)

	def test_items_without_history_are_excluded_and_counted(self):
		rows = [self._row(100, 300, 1000), self._row(900, 100, None, available=False)]
		result = ia.totals(rows, days=365)
		self.assertEqual(result["gmroi"], 0.1)
		self.assertEqual(result["items_without_stock_history"], 1)

	def test_customer_scope_has_no_stock_ratios(self):
		result = ia.totals([self._row(100, 300, 1000)], days=365, customer_scope=True)
		self.assertIsNone(result["gmroi"])
		self.assertIsNone(result["rotation"])
		self.assertIsNone(result["average_stock_value"])

	def test_cost_quality_totals(self):
		rows = [
			self._row(100, 300, 0, gross_revenue=400, cost_status="historical"),
			self._row(
				50,
				50,
				0,
				gross_revenue=100,
				cost_estimated_revenue=100,
				cost_estimated_lines=2,
				cost_estimated_amount=50,
				cost_estimated=True,
				cost_status="insufficient",
			),
		]
		quality = ia.totals(rows, days=30)["cost_quality"]
		self.assertEqual(quality["estimated_share"], 0.2)
		self.assertEqual(quality["estimated_lines"], 2)
		self.assertEqual(quality["estimated_amount"], 50)
		self.assertEqual(quality["status"], "partial")
		self.assertEqual(quality["insufficient_items"], 1)


def _sales_row(item_code, customer, **values):
	base = dict(
		qty=0,
		revenue=0,
		lines=1,
		gross_revenue=0,
		known_cost=0,
		unknown_qty=0,
		unknown_lines=0,
		unknown_revenue=0,
		list_amount=0,
		priced_revenue=0,
		promo_discount=0,
		deliveries=1,
	)
	return frappe._dict(item_code=item_code, customer=customer, customer_name=customer, **{**base, **values})


class TestItemAnalyticsEndpoint(unittest.TestCase):
	def _call(self, customer=None):
		sales = [
			_sales_row("A", "C1", qty=10, revenue=1000, gross_revenue=1000, known_cost=600),
			_sales_row("A", "C2", qty=10, revenue=1000, gross_revenue=1000, known_cost=600),
		]
		items = {"A": frappe._dict(name="A", item_name="Article A", valuation_rate=60)}
		movements = {"A": {"value_since": 0, "value_after": 0, "value_weight": 0}}
		with (
			patch("log.item_analytics_ops._require"),
			patch("log.item_analytics_ops._default_company", return_value="CO"),
			patch("log.item_analytics_ops._sales_rows", side_effect=lambda *a, **k: list(sales)),
			patch("log.item_analytics_ops._stock", return_value={"A": {"qty": 20, "value": 1200}}),
			patch("log.item_analytics_ops._expiring", return_value={}),
			patch("log.item_analytics_ops._stock_movements", return_value=movements) as read_movements,
			patch("log.item_analytics_ops._items", return_value=items),
			patch("log.item_analytics_ops._price_by_item", return_value={}),
			patch("log.item_analytics_ops._selling_price_list", return_value=None),
			patch("log.item_analytics_ops._buying_price_list", return_value=None),
			patch("log.item_analytics_ops._last_sales", return_value={"A": "2026-09-30"}),
			patch(
				"log.item_analytics_ops._stock_context",
				return_value={"as_of": "x", "valuation_pending": False},
			),
			patch("log.item_analytics_ops._filter_options", return_value={}),
			patch("log.item_analytics_ops.expiry_threshold_days", return_value=30),
			patch("log.item_analytics_ops.nowdate", return_value=TODAY),
		):
			result = get_item_analytics("2026-09-01", "2026-09-30", customer=customer)
		return result, read_movements

	def test_all_customers_uses_average_stock(self):
		result, read_movements = self._call()
		self.assertEqual(read_movements.call_count, 1)
		row = result["items"][0]
		self.assertEqual(row["average_stock_value"], 1200)
		self.assertEqual(row["gmroi"], round(800 * 365 / 30 / 1200, 2))
		self.assertEqual(result["totals"]["gmroi"], row["gmroi"])
		self.assertEqual(result["stock"]["as_of"], "x")

	def test_customer_filter_keeps_margin_and_hides_stock_ratios(self):
		result, read_movements = self._call(customer="C1")
		read_movements.assert_not_called()
		row = result["items"][0]
		self.assertEqual(row["margin"], 400)
		self.assertIsNone(row["gmroi"])
		self.assertIsNone(row["rotation"])
		self.assertIsNone(row["cover_days"])
		self.assertIsNone(row["quadrant"])
		self.assertEqual(row["stock_value"], 1200)
		self.assertIsNone(result["totals"]["gmroi"])
		self.assertEqual([a["code"] for a in row["alerts"]], [])
