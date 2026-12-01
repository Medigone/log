import random
import unittest
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import frappe

from log import stock_reservation, stock_sellable
from log.api.distribution import MANAGER_ROLES
from log.item_analytics_ops import _by_item, _period, get_item_analytics
from log.services import analytics_decisions as decisions
from log.services import analytics_settings, stock_position
from log.services import item_analytics as ia
from log.tests.db_stub import fake_db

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
			{"qty": 300, "revenue": 3000, "known_cost": 2000},
			{"qty": 20, "value": 100},
			last_sale=TODAY,
			position=_pos(20),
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
		self.assertEqual(opportunities["dormant"], {"amount": 800, "count": 2, "category": "tied_capital"})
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
		with fake_db(db):
			from log.item_analytics_ops import _stock_movements

			_stock_movements("CO", "2026-09-01", "2026-09-10")
		self.assertEqual(db.sql.call_count, 1)
		query, values = db.sql.call_args.args
		self.assertIn("is_cancelled = 0", query)
		self.assertIn("group by sle.item_code", query)
		self.assertEqual(values["days"], 10)


def _aggregate_like_sql(movements, from_date, to_date):
	"""Reproduit l'agrégat SQL de `_stock_movements` sur une liste de (date, qty, value)."""
	days = ia.period_days(from_date, to_date)
	start, end = date.fromisoformat(from_date), date.fromisoformat(to_date)
	result = dict.fromkeys(
		("value_since", "qty_since", "value_after", "qty_after", "value_weight", "qty_weight"), 0.0
	)
	for day, qty, value in movements:
		if day < start:
			continue
		weight = ia.movement_weight(day, start, days)
		result["value_since"] += value
		result["qty_since"] += qty
		result["value_weight"] += value * weight
		result["qty_weight"] += qty * weight
		if day > end:
			result["value_after"] += value
			result["qty_after"] += qty
	return result


def _daily_balances(movements, from_date, to_date):
	"""Référence : solde fin de journée recalculé jour par jour depuis tout l'historique."""
	start, end = date.fromisoformat(from_date), date.fromisoformat(to_date)
	values, qtys, day = [], [], start
	while day <= end:
		values.append(sum(value for when, _qty, value in movements if when <= day))
		qtys.append(sum(qty for when, qty, _value in movements if when <= day))
		day += timedelta(days=1)
	return values, qtys


class TestStockAverageReconstruction(unittest.TestCase):
	"""La reconstruction à rebours doit égaler la moyenne des soldes quotidiens, quel que soit l'historique."""

	def check(self, movements, from_date, to_date):
		current = {
			"qty": sum(qty for _d, qty, _v in movements),
			"value": sum(value for _d, _q, value in movements),
		}
		result = ia.stock_average(
			current,
			_aggregate_like_sql(movements, from_date, to_date),
			days=ia.period_days(from_date, to_date),
		)
		values, qtys = _daily_balances(movements, from_date, to_date)
		self.assertTrue(result["stock_history_available"])
		self.assertAlmostEqual(result["average_stock_value"], round(sum(values) / len(values), 2), places=2)
		self.assertAlmostEqual(result["average_stock_qty"], round(sum(qtys) / len(qtys), 3), places=3)
		self.assertAlmostEqual(result["closing_stock_value"], round(values[-1], 2), places=2)
		before = sum(v for d, _q, v in movements if d < date.fromisoformat(from_date))
		self.assertAlmostEqual(result["opening_stock_value"], round(before, 2), places=2)

	def test_random_histories_match_daily_simulation(self):
		rng = random.Random(20261201)
		today = date(2026, 12, 1)
		checked = 0
		for _case in range(300):
			days = rng.choice([1, 7, 30, 90, 365])
			end = today - timedelta(days=rng.choice([0, 0, 1, 15, 200]))
			start = end - timedelta(days=days - 1)
			movements, stock_qty, unit = [], 0.0, rng.uniform(10, 200)
			# Historique daté de 400 jours avant le début jusqu'à aujourd'hui, dans le désordre de saisie
			# (les mouvements antidatés n'ont pas d'effet particulier : seule la date de comptabilisation compte).
			for _ in range(rng.randint(0, 25)):
				day = start - timedelta(days=400) + timedelta(days=rng.randint(0, (today - start).days + 400))
				kind = rng.choice(["in", "out", "transfer", "revalue"])
				if kind == "in":
					qty = rng.randint(1, 50)
					movements.append((day, qty, qty * unit))
					stock_qty += qty
				elif kind == "out" and stock_qty > 0:
					qty = rng.randint(1, int(stock_qty))
					movements.append((day, -qty, -qty * unit))
					stock_qty -= qty
				elif kind == "transfer":
					# Sortie d'un dépôt, entrée dans un autre dépôt de la société, même jour : net nul.
					movements += [(day, -5, -5 * unit), (day, 5, 5 * unit)]
				else:
					# Revalorisation (réconciliation, frais d'approche) : valeur sans quantité.
					movements.append((day, 0, rng.uniform(0, 300)))
			movements.sort(key=lambda movement: movement[0])
			# On ne compare que des historiques sans solde fin de journée négatif (stock négatif interdit).
			if self.never_negative(movements):
				checked += 1
				self.check(movements, str(start), str(end))
		self.assertGreater(checked, 100)

	@staticmethod
	def never_negative(movements):
		balances: dict = {}
		for day, qty, value in movements:
			balance = balances.setdefault(day, [0.0, 0.0])
			balance[0] += qty
			balance[1] += value
		qty_total = value_total = 0.0
		for day in sorted(balances):
			qty_total += balances[day][0]
			value_total += balances[day][1]
			if qty_total < -1e-9 or value_total < -1e-6:
				return False
		return True

	def test_movement_after_the_period_is_removed_from_every_day(self):
		# Période 01-10/09 sans mouvement, réception de 1 000 le 20/09 : la moyenne de la période est 0.
		self.check([(date(2026, 9, 20), 10, 1000)], "2026-09-01", "2026-09-10")

	def test_first_and_last_day_weights(self):
		self.assertEqual(ia.movement_weight("2026-09-01", "2026-09-01", 10), 0)
		self.assertEqual(ia.movement_weight("2026-09-10", "2026-09-01", 10), 9)
		self.assertEqual(ia.movement_weight("2026-09-11", "2026-09-01", 10), 10)
		self.assertEqual(ia.movement_weight("2027-01-01", "2026-09-01", 10), 10)
		# Entrée le dernier jour : comptée dans la valeur fin de journée de ce jour uniquement (1/10).
		self.check([(date(2026, 9, 10), 1, 100)], "2026-09-01", "2026-09-10")

	def test_negative_quantity_reconstruction_is_unavailable(self):
		# Valeur cohérente mais quantité d'ouverture négative (stock négatif ou écart Bin / grand livre).
		result = ia.stock_average({"qty": 0, "value": 0}, {"qty_since": 5, "value_since": 0}, days=30)
		self.assertFalse(result["stock_history_available"])
		self.assertEqual(result["stock_history_issue"], "negative_reconstruction")

	def test_rounding_noise_is_tolerated(self):
		result = ia.stock_average(
			{"qty": 10, "value": 1000}, {"value_since": 1000.4, "qty_since": 10}, days=30
		)
		self.assertTrue(result["stock_history_available"])
		self.assertEqual(result["opening_stock_value"], 0)


class TestCostQuality(unittest.TestCase):
	def test_historical_costs(self):
		quality = ia.cost_quality({"lines": 3, "unknown_lines": 0, "gross_revenue": 900}, 10)
		self.assertEqual(quality["cost_status"], "historical")
		self.assertEqual(quality["cost_coverage"], 1)

	def test_partially_estimated_costs(self):
		quality = ia.cost_quality(
			{"lines": 4, "unknown_lines": 1, "unknown_qty": 2, "gross_revenue": 1000, "unknown_revenue": 100},
			30,
		)
		self.assertEqual(quality["cost_status"], "moderate")
		self.assertEqual(quality["cost_estimated_share"], 0.1)
		self.assertEqual(quality["cost_estimated_amount"], 60)
		self.assertEqual(quality["cost_coverage"], 0.9)

	def test_reliability_thresholds(self):
		def status(share, source="stock", rate=10):
			return ia.cost_status(4, 1, share, rate, fallback_source=source)

		self.assertEqual(ia.cost_status(4, 0, 0, 10), "historical")
		self.assertEqual(status(0.01), "high")
		self.assertEqual(status(0.0499), "high")
		self.assertEqual(status(0.05), "moderate")
		self.assertEqual(status(0.1999), "moderate")
		self.assertEqual(status(0.20), "insufficient")
		# Pas de coût de substitution fiable : insuffisant quel que soit le pourcentage.
		self.assertEqual(status(0.001, source=None, rate=0), "insufficient")
		# Substitut issu du seul tarif d'achat : jamais mieux que « modérée ».
		self.assertEqual(status(0.01, source="buying_price"), "moderate")
		# Seuils paramétrables.
		self.assertEqual(ia.cost_status(4, 1, 0.08, 10, high_share=0.1, insufficient_share=0.3), "high")

	def test_fallback_source(self):
		self.assertEqual(ia.unit_cost_with_source(10, 500, 40, 30), (50, "stock"))
		self.assertEqual(ia.unit_cost_with_source(0, 0, 40, 30), (40, "valuation"))
		self.assertEqual(ia.unit_cost_with_source(0, 0, 0, 30), (30, "buying_price"))
		self.assertEqual(ia.unit_cost_with_source(0, 0, 0, 0), (0, None))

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

	def test_estimated_margin_loss_alert_is_never_certain(self):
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
		self.assertEqual(row["cost_status"], "moderate")
		self.assertTrue(alert["estimated"])
		self.assertEqual(alert["basis"], "estimated")
		self.assertEqual(alert["confidence"], "medium")
		historical = _metrics(
			{**sales, "unknown_qty": 0, "unknown_lines": 0, "unknown_revenue": 0}, last_sale=TODAY
		)
		certain = next(a for a in ia.item_alerts(historical, days=30) if a["code"] == "negative_margin")
		self.assertFalse(certain["estimated"])
		self.assertEqual(certain["confidence"], "high")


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
				cost_estimated_revenue=50,
				cost_estimated_lines=2,
				cost_estimated_amount=50,
				cost_estimated=True,
				cost_status="insufficient",
			),
		]
		quality = ia.totals(rows, days=30)["cost_quality"]
		self.assertEqual(quality["estimated_share"], 0.1)
		self.assertEqual(quality["estimated_lines"], 2)
		self.assertEqual(quality["estimated_amount"], 50)
		self.assertEqual(quality["status"], "moderate")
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
	@property
	def positions(self):
		return {"A": _pos(20)}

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
			patch(
				"log.item_analytics_ops._current_situation",
				return_value={"positions": self.positions, "batches": {}, "purchase_orders": {}},
			) as read_situation,
			patch(
				"log.services.analytics_settings.get_settings", return_value=analytics_settings.resolve({})
			),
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
		self.read_situation = read_situation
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


class TestEndpointScope(TestItemAnalyticsEndpoint):
	def test_customer_scope_skips_current_stock_situation(self):
		self._call(customer="C1")
		self.read_situation.assert_not_called()


class TestAnalyticsSettings(unittest.TestCase):
	def test_defaults_and_stored_values(self):
		defaults = analytics_settings.resolve({})
		self.assertEqual(defaults["seuil_stock_dormant_jours"], 90)
		self.assertEqual(defaults["seuil_fiabilite_elevee"], 5)
		self.assertEqual(defaults["seuil_fiabilite_insuffisante"], 20)
		stored = analytics_settings.resolve({"seuil_surstock_jours": "150", "seuil_remise_commerciale": ""})
		self.assertEqual(stored["seuil_surstock_jours"], 150)
		self.assertEqual(stored["seuil_remise_commerciale"], 10)
		self.assertEqual(
			analytics_settings.resolve({"seuil_surstock_jours": 999999})["seuil_surstock_jours"], 3650
		)

	def test_engine_thresholds_convert_percentages(self):
		engine = analytics_settings.engine_thresholds(analytics_settings.resolve({}))
		self.assertEqual(engine["discount_rate"], 0.1)
		self.assertEqual(engine["cost_high_share"], 0.05)
		self.assertEqual(engine["cost_insufficient_share"], 0.2)
		self.assertEqual(engine["low_cover_days"], 7)

	@patch("log.services.analytics_settings.frappe.throw", side_effect=_raise_throw)
	def test_validation(self, _throw):
		analytics_settings.validate(analytics_settings.resolve({}))
		with self.assertRaises(Exception) as raised:
			analytics_settings.validate(
				analytics_settings.resolve({"seuil_fiabilite_elevee": 25}, clamp=False)
			)
		self.assertIn("fiabilité élevée", str(raised.exception))
		with self.assertRaises(Exception):
			analytics_settings.validate(
				analytics_settings.resolve({"seuil_couverture_faible_jours": 200}, clamp=False)
			)
		with self.assertRaises(Exception):
			analytics_settings.validate({"seuil_remise_commerciale": 150})

	def test_expiry_threshold_is_not_duplicated(self):
		self.assertNotIn("seuil_dlc_proche_jours", analytics_settings.FIELDS)


def _commit(name, ordered, reserved=0, *, out=0, delivery=None, order="SO-1", item="A", warehouse="Dépôt"):
	"""Ligne d'engagement telle que `open_commitment_lines` la renvoie (quantités brutes, puis sorties)."""
	row = {
		"name": name,
		"parent": order,
		"item_code": item,
		"warehouse": warehouse,
		"qty": ordered,
		"reserved": reserved,
		"delivery_date": delivery,
	}
	return stock_reservation.line_commitments([row], {name: out})[0]


def _stock(physical, vehicles=0, expired=0):
	"""Ligne de `stock_sellable.stock_breakdown` : vendable = physique - véhicules - périmé."""
	return {
		"physical_qty": physical,
		"vehicle_qty": vehicles,
		"non_sellable_qty": 0,
		"expired_qty": expired,
		"sellable_qty": max(physical - vehicles - expired, 0),
	}


def _pos(physical, vehicles=0, lines=(), expired=0):
	return {
		**stock_position.position(_stock(physical, vehicles, expired), list(lines)),
		"commitment_lines": list(lines),
	}


class TestStockPosition(unittest.TestCase):
	def test_available_definitions(self):
		# 100 au total dont 20 en véhicule, 5 périmés au dépôt ; une ligne réservée 30/30, une ligne 20 non réservée.
		position = stock_position.position(_stock(100, 20, 5), [_commit("L1", 30, 30), _commit("L2", 20)])
		self.assertEqual(position["depot_qty"], 80)
		self.assertEqual(position["sellable_qty"], 75)
		self.assertEqual(position["reserved_qty"], 30)
		self.assertEqual(position["open_order_qty"], 50)
		self.assertEqual(position["available_qty"], 45)
		# Engagements ligne par ligne : 30 + 20, la réservation n'est pas retranchée une seconde fois.
		self.assertEqual(position["net_available_qty"], 25)

	def test_line_level_commitments_do_not_compensate_between_orders(self):
		# Ligne 1 : réservation (8) au-delà du commandé (3), incohérente ; ligne 2 : 5 commandés sans réservation.
		# max(Σ commandes, Σ réservations) = max(8, 8) = 8 masquerait la commande 2 ; par ligne : 8 + 5 = 13.
		lines = [_commit("L1", 3, 8, order="SO-1"), _commit("L2", 5, order="SO-2")]
		self.assertEqual(stock_position.position(_stock(10), lines)["net_available_qty"], -3)

	def test_line_commitment_deducts_what_left_the_depot(self):
		# 10 commandés, 4 sortis, réservation stockée 8 (4 sortis + 4 ouverts) : reste 6, réservé 4.
		line = _commit("L1", 10, 8, out=4)
		self.assertEqual((line["ordered"], line["reserved"], line["committed"]), (6, 4, 6))
		self.assertEqual(
			stock_reservation.line_commitments(
				[{"name": "L2", "item_code": "A", "qty": 5, "reserved": 5, "delivery_date": None}], {"L2": 5}
			),
			[],
		)

	def test_commitments_are_scoped_to_the_company_and_its_depots(self):
		db = MagicMock()
		db.has_column.return_value = True
		db.sql.return_value = [
			frappe._dict(
				name="L1",
				parent="SO-1",
				item_code="A",
				warehouse="Dépôt CO1",
				qty=5,
				reserved=5,
				delivery_date=None,
			),
			frappe._dict(
				name="L2",
				parent="SO-2",
				item_code="A",
				warehouse="Dépôt CO2",
				qty=7,
				reserved=0,
				delivery_date=None,
			),
			frappe._dict(
				name="L3", parent="SO-3", item_code="A", warehouse=None, qty=2, reserved=0, delivery_date=None
			),
		]
		with (
			fake_db(db),
			patch.object(stock_reservation, "consumed_qty_by_so_item", return_value={}),
		):
			lines = stock_reservation.open_commitment_lines("CO1", {"Dépôt CO1"}, ["A"])
		query, values = db.sql.call_args.args
		self.assertIn("so.company = %(company)s", query)
		self.assertEqual(values["company"], "CO1")
		self.assertEqual(values["closed"], stock_reservation.CLOSED_ORDER_STATUSES)
		self.assertEqual([line["name"] for line in lines], ["L1", "L3"])

	def test_positions_split_vehicles_and_expired_depot_batches(self):
		bins = [
			frappe._dict(item_code="A", warehouse="Dépôt", actual_qty=50),
			frappe._dict(item_code="A", warehouse="Camion 1", actual_qty=10),
		]
		batches = [
			{"item_code": "A", "warehouse": "Dépôt", "qty": 4, "expiry_date": "2026-09-01", "batch_no": "L1"},
			{
				"item_code": "A",
				"warehouse": "Camion 1",
				"qty": 2,
				"expiry_date": "2026-09-01",
				"batch_no": "L1",
			},
			{"item_code": "A", "warehouse": "Dépôt", "qty": 9, "expiry_date": "2027-01-01", "batch_no": "L2"},
		]
		warehouses = {
			"all": {"Dépôt", "Camion 1"},
			"sellable": {"Dépôt"},
			"non_sellable": set(),
			"vehicles": {"Camion 1"},
		}
		with (
			patch.object(stock_sellable, "classify_warehouses", return_value=warehouses),
			patch.object(stock_sellable, "_bin_rows", return_value=bins),
			patch.object(stock_position, "_receiving_warehouses", return_value=["Dépôt"]),
			patch.object(
				stock_position, "open_commitment_lines", return_value=[_commit("S1", 8, 6)]
			) as read_commitments,
		):
			result = stock_position.stock_positions("CO", ["A"], TODAY, batches=batches)["A"]
		read_commitments.assert_called_once_with("CO", {"Dépôt"}, ["A"])
		self.assertEqual(result["physical_qty"], 60)
		self.assertEqual(result["vehicle_qty"], 10)
		self.assertEqual(result["expired_qty"], 4)
		self.assertEqual(result["open_order_qty"], 8)
		self.assertEqual(result["available_qty"], 50 - 4 - 6)
		self.assertEqual(result["net_available_qty"], 50 - 4 - 8)
		self.assertEqual(len(result["commitment_lines"]), 1)

	def test_batch_balances_are_scoped_to_the_company_and_merge_sources(self):
		db = MagicMock()
		db.sql.side_effect = [
			[frappe._dict(item_code="A", batch_no="L1", warehouse="Dépôt", qty=5, expiry_date="2027-01-01")],
			[
				frappe._dict(
					item_code="A", batch_no="L1", warehouse="Dépôt", qty=2, expiry_date="2027-01-01"
				),
				frappe._dict(
					item_code="A", batch_no="L0", warehouse="Dépôt", qty=1, expiry_date="2026-12-01"
				),
			],
		]
		with fake_db(db):
			rows = stock_position.batch_balances("CO", ["A"])
		for call in db.sql.call_args_list:
			self.assertIn("sle.company = %(company)s", call.args[0])
			self.assertIn("is_cancelled = 0", call.args[0])
			# Les soldes négatifs d'une source ne sont pas éliminés avant la fusion.
			self.assertNotIn("having", call.args[0].lower())
		self.assertIn("coalesce(sle.serial_and_batch_bundle, '') = ''", db.sql.call_args_list[1].args[0])
		self.assertEqual({(r["batch_no"], r["qty"]) for r in rows}, {("L1", 7), ("L0", 1)})

	def test_signed_movements_of_both_sources_are_merged_before_filtering(self):
		# Réception historique +100 (ancien champ batch_no), sortie -70 par bundle : solde 30, pas 100.
		rows = [
			{
				"item_code": "A",
				"batch_no": "L1",
				"warehouse": "Dépôt",
				"qty": -70,
				"expiry_date": "2027-01-01",
			},
			{
				"item_code": "A",
				"batch_no": "L1",
				"warehouse": "Dépôt",
				"qty": 100,
				"expiry_date": "2027-01-01",
			},
			# Lot entièrement sorti par bundle après une entrée historique : absent.
			{
				"item_code": "A",
				"batch_no": "L2",
				"warehouse": "Dépôt",
				"qty": 40,
				"expiry_date": "2027-01-01",
			},
			{
				"item_code": "A",
				"batch_no": "L2",
				"warehouse": "Dépôt",
				"qty": -40,
				"expiry_date": "2027-01-01",
			},
			# Même lot dans deux entrepôts : soldes séparés.
			{
				"item_code": "A",
				"batch_no": "L1",
				"warehouse": "Camion",
				"qty": 5,
				"expiry_date": "2027-01-01",
			},
		]
		merged = stock_position.merge_batch_movements(rows)
		self.assertEqual(
			sorted((r["batch_no"], r["warehouse"], r["qty"]) for r in merged),
			[("L1", "Camion", 5), ("L1", "Dépôt", 30)],
		)

	def test_preselection_ignores_global_batch_qty_and_disabled_flag(self):
		with patch.object(stock_position.frappe, "get_all", return_value=["A"]) as get_all:
			result = stock_position.items_with_expiring_batches("2027-01-01", ["A", "B"])
		filters = get_all.call_args.kwargs["filters"]
		self.assertEqual(set(filters), {"expiry_date", "item"})
		self.assertEqual(result, {"A"})
		self.assertEqual(stock_position.items_with_expiring_batches("2027-01-01", []), set())


def _lot(batch, qty, expiry):
	return {"batch_no": batch, "warehouse": "Dépôt", "qty": qty, "expiry_date": expiry}


class TestFefoExpiryRisk(unittest.TestCase):
	def test_batch_sold_before_expiry_is_not_at_risk(self):
		risk = decisions.fefo_expiry_risk(
			[_lot("L1", 30, "2026-11-04")], daily_qty=2, today=TODAY, unit_cost=10
		)
		self.assertEqual(risk["at_risk_qty"], 0)

	def test_slow_sales_leave_part_of_the_batch_at_risk(self):
		# 30 j avant DLC à 0,5/j : 15 vendus, 15 à risque.
		risk = decisions.fefo_expiry_risk(
			[_lot("L1", 30, "2026-11-04")], daily_qty=0.5, today=TODAY, unit_cost=10
		)
		self.assertEqual(risk["at_risk_qty"], 15)
		self.assertEqual(risk["at_risk_value"], 150)
		self.assertEqual(risk["risk_days"], 30)

	def test_fefo_order_consumes_short_batches_first(self):
		# L1 (10 j) puis L2 (40 j), 1/j : L1 écoulé en 10 j, L2 dispose de 30 j pour 50 unités -> 20 à risque.
		lots = [_lot("L2", 50, "2026-11-14"), _lot("L1", 10, "2026-10-15")]
		risk = decisions.fefo_expiry_risk(lots, daily_qty=1, today=TODAY, unit_cost=1)
		self.assertEqual(risk["at_risk_qty"], 20)
		self.assertEqual(
			[(b["batch_no"], b["at_risk_qty"]) for b in risk["batches"]], [("L1", 0), ("L2", 20)]
		)

	def test_unsold_short_batch_delays_the_next_one(self):
		# L1 expire à 10 j avec un reste : les ventes passent à L2 à partir du jour 10 seulement.
		lots = [_lot("L1", 30, "2026-10-15"), _lot("L2", 20, "2026-10-25")]
		risk = decisions.fefo_expiry_risk(lots, daily_qty=1, today=TODAY, unit_cost=1)
		self.assertEqual([b["at_risk_qty"] for b in risk["batches"]], [20, 10])

	def test_open_orders_are_not_added_to_the_forecast_twice(self):
		# 20 commandés pour demain, prévision 0,5/j : demande cumulée = max(20, 0,5 x t) ; à J+30, 20 (pas 35).
		risk = decisions.fefo_expiry_risk(
			[_lot("L1", 30, "2026-11-04")],
			daily_qty=0.5,
			today=TODAY,
			commitments=[_commit("S1", 20)],
			unit_cost=1,
		)
		self.assertEqual(risk["at_risk_qty"], 10)

	def test_reservation_delivered_after_expiry_does_not_save_the_batch(self):
		# Lot de 100 expirant dans 5 j, commande réservée de 100 livrée dans 15 j : le lot reste à risque.
		risk = decisions.fefo_expiry_risk(
			[_lot("L1", 100, "2026-10-10"), _lot("L2", 100, "2027-01-01")],
			daily_qty=0,
			today=TODAY,
			commitments=[_commit("S1", 100, 100, delivery="2026-10-20")],
			unit_cost=1,
		)
		by_batch = {b["batch_no"]: b for b in risk["batches"]}
		self.assertEqual(by_batch["L1"]["at_risk_qty"], 100)
		self.assertEqual(by_batch["L2"]["at_risk_qty"], 0)

	def test_batch_assigned_by_pick_list_is_the_one_consumed(self):
		lots = [_lot("L1", 10, "2026-10-10"), _lot("L2", 10, "2026-12-01")]
		line = _commit("S1", 10, 10, delivery="2026-10-07")
		free = decisions.fefo_expiry_risk(lots, daily_qty=0, today=TODAY, commitments=[line], unit_cost=1)
		self.assertEqual({b["batch_no"]: b["at_risk_qty"] for b in free["batches"]}, {"L1": 0, "L2": 10})
		assigned = decisions.fefo_expiry_risk(
			lots,
			daily_qty=0,
			today=TODAY,
			commitments=[line],
			assignments={"S1": [{"batch_no": "L2", "warehouse": "Dépôt", "qty": 10}]},
			unit_cost=1,
		)
		self.assertEqual({b["batch_no"]: b["at_risk_qty"] for b in assigned["batches"]}, {"L1": 10, "L2": 0})

	def test_not_evaluated_batches_are_not_shown_as_sellable(self):
		risk = decisions.fefo_expiry_risk(
			[_lot("L2", 50, "2028-01-01")], daily_qty=1, today=TODAY, unit_cost=1, horizon_days=180
		)
		lot = risk["batches"][0]
		self.assertIsNone(lot["sellable_qty"])
		self.assertIsNone(lot["at_risk_qty"])
		self.assertEqual(lot["not_evaluated_qty"], 50)
		self.assertEqual((risk["sellable_qty"], risk["not_evaluated_qty"], risk["at_risk_qty"]), (0, 50, 0))

	def test_expired_batches_are_separate_from_future_risk(self):
		lots = [_lot("OLD", 8, "2026-10-01"), _lot("L1", 30, "2026-11-04")]
		risk = decisions.fefo_expiry_risk(lots, daily_qty=1, today=TODAY, unit_cost=5)
		self.assertEqual(risk["expired_qty"], 8)
		self.assertEqual(risk["expired_value"], 40)
		self.assertEqual(risk["at_risk_qty"], 0)

	def test_batches_beyond_the_horizon_are_not_evaluated(self):
		lots = [_lot("L1", 5, "2026-10-25"), _lot("L2", 50, "2028-01-01")]
		risk = decisions.fefo_expiry_risk(lots, daily_qty=0, today=TODAY, unit_cost=1, horizon_days=180)
		self.assertEqual(risk["at_risk_qty"], 5)
		self.assertFalse(risk["batches"][1]["evaluated"])

	def test_no_sales_means_whole_batch_at_risk(self):
		risk = decisions.fefo_expiry_risk(
			[_lot("L1", 12, "2027-02-01")], daily_qty=0, today=TODAY, unit_cost=1
		)
		self.assertEqual(risk["at_risk_qty"], 12)

	def test_batch_valid_on_its_expiry_day_is_not_expired(self):
		risk = decisions.fefo_expiry_risk([_lot("L1", 1, TODAY)], daily_qty=0, today=TODAY, unit_cost=1)
		self.assertEqual(risk["expired_qty"], 0)
		self.assertEqual(risk["at_risk_qty"], 1)


class TestStockoutRisk(unittest.TestCase):
	def risk(self, **kwargs):
		values = {
			"sellable": 100,
			"daily_qty": 50,
			"commitments": [],
			"purchase_orders": [],
			"today": TODAY,
			"lead_time_days": 7,
			"low_cover_days": 7,
			"unit_margin": 10,
		}
		return decisions.stockout_risk(**{**values, **kwargs})

	def test_temporary_stockout_before_a_receipt(self):
		# 100 en stock, 50/j, 500 attendus à J+7 (12/10), délai 7 j.
		risk = self.risk(
			purchase_orders=[{"qty": 500, "expected_date": "2026-10-12", "sellable_warehouse": True}]
		)
		prudent = risk["prudent"]
		self.assertEqual(prudent["depletion_date"], "2026-10-07")
		self.assertEqual(prudent["first_shortage_date"], "2026-10-08")
		self.assertEqual(prudent["stockout_days"], 5)
		self.assertEqual(prudent["unmet_qty"], 250)
		self.assertEqual(prudent["margin_at_risk"], 2500)
		self.assertEqual(prudent["recovery_date"], "2026-10-13")
		self.assertEqual(risk["supply"]["dated"], 500)

	def test_late_and_undated_receipts_only_count_in_the_optimistic_scenario(self):
		risk = self.risk(
			purchase_orders=[
				{"qty": 300, "expected_date": "2026-10-01", "sellable_warehouse": True},
				{"qty": 200, "expected_date": None, "sellable_warehouse": True},
			]
		)
		self.assertEqual(risk["prudent"]["unmet_qty"], 250)
		self.assertEqual(risk["optimistic"]["unmet_qty"], 0)
		self.assertEqual((risk["supply"]["late"], risk["supply"]["undated"]), (300, 200))

	def test_receipts_outside_the_horizon_or_the_sales_depots_do_not_count(self):
		risk = self.risk(
			purchase_orders=[
				{"qty": 400, "expected_date": "2026-12-01", "sellable_warehouse": True},
				{"qty": 400, "expected_date": "2026-10-06", "sellable_warehouse": False},
			]
		)
		self.assertEqual(risk["prudent"]["unmet_qty"], 250)
		self.assertEqual((risk["supply"]["beyond_horizon"], risk["supply"]["other_warehouse"]), (400, 400))

	def test_existing_deficit_is_a_shortage_from_tomorrow(self):
		# 150 déjà commandés sans date, 100 vendables, aucune autre demande : 50 non servis dès J+1.
		risk = self.risk(daily_qty=0, commitments=[_commit("S1", 150)])
		self.assertEqual(risk["prudent"]["first_shortage_in_days"], 1)
		self.assertEqual(risk["prudent"]["depletion_date"], TODAY)
		self.assertEqual(risk["prudent"]["unmet_qty"], 50)
		self.assertIsNone(risk["prudent"]["recovery_date"])

	def test_open_orders_are_part_of_the_forecast(self):
		# 10/j prévus, 30 commandés pour demain : demande sur 7 j = 70, pas 100.
		risk = self.risk(daily_qty=10, commitments=[_commit("S1", 30)])
		self.assertEqual(risk["demand_qty"], 70)
		self.assertEqual(risk["prudent"]["unmet_qty"], 0)

	def test_no_demand_no_simulation(self):
		self.assertIsNone(self.risk(daily_qty=0))

	def test_negative_margin_is_not_a_margin_at_risk(self):
		self.assertEqual(self.risk(unit_margin=-5)["prudent"]["margin_at_risk"], 0)

	def test_unknown_unit_margin_is_not_shown_as_zero(self):
		# Aucune vente sur la période (commandes ouvertes seules) : marge non estimable, pas 0.
		risk = self.risk(daily_qty=0, commitments=[_commit("S1", 150)], unit_margin=None)
		self.assertIsNone(risk["prudent"]["margin_at_risk"])
		self.assertEqual(risk["prudent"]["unmet_qty"], 50)

	def test_demand_timeline_due_dates(self):
		timeline = decisions.demand_timeline(
			daily_qty=0,
			commitments=[_commit("S1", 4, delivery="2026-10-08"), _commit("S2", 2)],
			today=TODAY,
			days=4,
		)
		self.assertEqual(timeline, [2, 0, 4, 0])


def _row_with_situation(**overrides):
	row = _metrics(
		overrides.pop("sales", None),
		overrides.pop("stock", {"qty": 100, "value": 10000}),
		last_sale=overrides.pop("last_sale", "2026-05-01"),
		position=overrides.pop("position", _pos(100)),
		batches=overrides.pop("batches", None),
		purchase_orders=overrides.pop("purchase_orders", None),
		**overrides,
	)
	return row


class TestImpactCategories(unittest.TestCase):
	def test_dormant_stock_excludes_capital_already_at_risk(self):
		# 100 unités à 100 DA, aucune vente depuis mai, 30 unités d'un lot qui expire dans 20 j.
		row = _row_with_situation(batches=[_lot("L1", 30, "2026-10-25"), _lot("L2", 70, "2027-06-01")])
		alerts = {a["code"]: a for a in ia.item_alerts(row, days=30)}
		# Seul le lot dans l'horizon de projection (180 j) est évalué : L2 (juin 2027) ne l'est pas.
		self.assertEqual(alerts["expiry"]["impact_amount"], 3000)
		self.assertEqual(alerts["expiry"]["impact_category"], "capital_at_risk")
		self.assertEqual(alerts["dormant"]["impact_category"], "tied_capital")
		self.assertEqual(alerts["dormant"]["impact_amount"], 7000)
		impacts = decisions.item_impacts(list(alerts.values()))
		self.assertEqual(impacts["tied_capital"] + impacts["capital_at_risk"], 10000)

	def test_expired_and_future_risk_are_distinct_alerts(self):
		row = _row_with_situation(
			sales={"qty": 30, "revenue": 4500, "known_cost": 3000, "lines": 3, "gross_revenue": 4500},
			last_sale=TODAY,
			batches=[_lot("OLD", 10, "2026-09-30"), _lot("L1", 90, "2026-11-04")],
		)
		alerts = {a["code"]: a for a in ia.item_alerts(row, days=30)}
		self.assertEqual(alerts["expired"]["impact_amount"], 1000)
		self.assertEqual(alerts["expired"]["severity"], "urgent")
		# 1 vente/j pendant 30 j sur 90 : 60 à risque.
		self.assertEqual(alerts["expiry"]["impact_amount"], 6000)
		self.assertTrue(alerts["expiry"]["estimated"])

	def test_overstock_excess_excludes_capital_at_risk(self):
		row = _row_with_situation(
			sales={"qty": 10, "revenue": 1500, "known_cost": 1000, "lines": 1, "gross_revenue": 1500},
			last_sale=TODAY,
			batches=[_lot("L1", 20, "2026-10-20")],
		)
		alerts = {a["code"]: a for a in ia.item_alerts(row, days=30)}
		# Couverture 300 j > 120 : excédent 10 000 x (1 - 120/300) = 6 000, moins ~1 950 menacés.
		self.assertAlmostEqual(
			alerts["overstock"]["impact_amount"], round(6000 - alerts["expiry"]["impact_amount"], 2), places=2
		)

	def test_stockout_alert_follows_the_prudent_simulation(self):
		# 2 ventes/j, 10 vendables, délai par défaut 7 j : épuisé à J+5, 4 u. non servies, marge 50 DA/u.
		sales = {"qty": 60, "revenue": 9000, "known_cost": 6000, "lines": 5, "gross_revenue": 9000}
		row = _row_with_situation(
			sales=sales, stock={"qty": 10, "value": 1000}, last_sale=TODAY, position=_pos(10)
		)
		alert = next(a for a in ia.item_alerts(row, days=30) if a["code"] == "low_cover")
		self.assertEqual(alert["value"], 5)
		self.assertEqual(alert["horizon_days"], 6)
		self.assertEqual(alert["impact_amount"], 200)
		self.assertEqual(alert["impact_category"], "future_margin")
		self.assertEqual(alert["severity"], "urgent")
		self.assertEqual(alert["confidence"], "medium")
		self.assertIn("scénario prudent", alert["calculation_basis"])
		covered = _row_with_situation(
			sales=sales,
			stock={"qty": 10, "value": 1000},
			last_sale=TODAY,
			position=_pos(10),
			purchase_orders=[{"qty": 50, "expected_date": "2026-10-07", "sellable_warehouse": True}],
		)
		self.assertNotIn("low_cover", [a["code"] for a in ia.item_alerts(covered, days=30)])
		late = _row_with_situation(
			sales=sales,
			stock={"qty": 10, "value": 1000},
			last_sale=TODAY,
			position=_pos(10),
			purchase_orders=[{"qty": 50, "expected_date": "2026-09-20", "sellable_warehouse": True}],
		)
		alert = next(a for a in ia.item_alerts(late, days=30) if a["code"] == "low_cover")
		self.assertEqual(alert["impact_amount"], 200)
		self.assertIn("optimiste : 0 u.", alert["calculation_basis"])
		self.assertIn("4 u. non servies", alert["calculation_basis"])

	def test_impact_summary_keeps_categories_apart(self):
		rows = [
			_row_with_situation(batches=[_lot("L1", 30, "2026-10-25")]),
			_metrics({"qty": 10, "revenue": 800, "known_cost": 1000, "lines": 2, "gross_revenue": 800}),
		]
		ia.finalize_items(rows, days=30)
		summary = ia.impact_summary(rows)
		self.assertEqual(set(summary), set(decisions.IMPACT_CATEGORIES))
		self.assertEqual(summary["realized_loss"]["amount"], 200)
		self.assertEqual(summary["capital_at_risk"]["amount"], 3000)
		self.assertEqual(summary["capital_at_risk"]["estimated_amount"], 3000)
		self.assertEqual(summary["tied_capital"]["amount"], 7000)
		self.assertNotIn("total", summary)


class TestPriorities(unittest.TestCase):
	def test_urgent_risk_ranks_before_larger_tied_capital(self):
		big_dormant = _row_with_situation(stock={"qty": 1000, "value": 900000}, position=_pos(1000))
		expired = _row_with_situation(
			stock={"qty": 10, "value": 500},
			last_sale=TODAY,
			sales={"qty": 30, "revenue": 900, "known_cost": 600, "lines": 1, "gross_revenue": 900},
			position=_pos(10),
			batches=[_lot("OLD", 5, "2026-09-01")],
		)
		rows = [big_dormant, expired]
		ia.finalize_items(rows, days=30)
		ranked = sorted(rows, key=lambda row: row["priority"]["rank"])
		self.assertIs(ranked[0], expired)
		self.assertEqual(expired["priority"]["tier"], "urgent")
		self.assertIn("lots périmés", expired["priority"]["reason"])
		self.assertIn("capital menacé", expired["priority"]["reason"])
		self.assertEqual(expired["priority"]["category"], "capital_at_risk")
		self.assertEqual(big_dormant["priority"]["tier"], "planned")
		# L'impact de l'article est celui de l'alerte prioritaire, pas une somme.
		self.assertEqual(expired["impact"], expired["priority"]["amount"])

	def test_low_confidence_ranks_after_reliable_alerts_of_the_same_tier(self):
		reliable = decisions.make_alert("dormant", tone="danger", amount=100, confidence="high")
		weak = decisions.make_alert("overstock", tone="warning", amount=5000, confidence="low")
		self.assertLess(decisions.priority_key(reliable), decisions.priority_key(weak))

	def test_tiers_follow_horizons(self):
		tier = decisions.tier_for
		self.assertEqual(tier("expiry", 5, urgent_days=7, priority_days=30), "urgent")
		self.assertEqual(tier("expiry", 20, urgent_days=7, priority_days=30), "priority")
		self.assertEqual(tier("expiry", 90, urgent_days=7, priority_days=30), "planned")
		self.assertEqual(tier("negative_margin", None, urgent_days=7, priority_days=30), "priority")
		self.assertEqual(tier("dormant", None, urgent_days=7, priority_days=30), "planned")


class TestPilotageExpiryScope(unittest.TestCase):
	def test_pilotage_reads_company_batches_not_global_batch_qty(self):
		from log import pilotage_ops

		balances = [
			{"item_code": "A", "batch_no": "L1", "warehouse": "Dépôt", "qty": 4, "expiry_date": "2026-10-20"},
			{"item_code": "A", "batch_no": "L2", "warehouse": "Dépôt", "qty": 9, "expiry_date": "2027-06-01"},
		]
		with (
			patch.object(pilotage_ops, "_default_company", return_value="CO"),
			patch.object(stock_position, "items_in_stock", return_value={"A", "B"}),
			patch.object(stock_position, "items_with_expiring_batches", return_value={"A"}) as preselect,
			patch.object(stock_position, "batch_balances", return_value=balances) as read,
			patch.object(
				pilotage_ops.frappe,
				"get_all",
				return_value=[frappe._dict(name="A", item_name="Article A", valuation_rate=10)],
			),
			patch.object(stock_sellable, "warehouse_valuation_rates", return_value={}),
		):
			result = pilotage_ops._expiry(TODAY)
		read.assert_called_once_with("CO", {"A"})
		self.assertEqual(preselect.call_args.args[1], {"A", "B"})
		self.assertEqual(result["buckets"]["d30"], 40)
		self.assertEqual(sum(result["buckets"].values()), 40)


class TestBenchmark(unittest.TestCase):
	def test_benchmark_measures_sql_and_payload_without_writing(self):
		from log import analytics_benchmark, item_analytics_ops, pilotage_ops

		db = MagicMock()
		db.sql.return_value = []

		def endpoint(**_kwargs):
			frappe.db.sql("select 1")
			frappe.db.sql("select 2")
			return {"items": [{"item_code": "A"}]}

		with (
			fake_db(db),
			patch.object(analytics_benchmark.frappe, "set_user"),
			patch.object(analytics_benchmark, "nowdate", return_value=TODAY),
			patch.object(item_analytics_ops, "get_item_analytics", side_effect=endpoint),
			patch.object(item_analytics_ops, "get_customer_analytics", side_effect=endpoint),
			patch.object(pilotage_ops, "get_stock_operations", side_effect=endpoint),
		):
			report = analytics_benchmark.run(periods=[30], runs=2)
		self.assertEqual([entry["endpoint"] for entry in report], ["articles", "clients", "pilotage_stock"])
		self.assertEqual(report[0]["queries"], 2)
		self.assertEqual(report[0]["rows"], 1)
		self.assertGreater(report[0]["json_bytes"], 0)
		db.rollback.assert_called_once()
		db.commit.assert_not_called()


class TestSingleRiskPerItem(unittest.TestCase):
	def test_one_amount_per_category_and_item(self):
		# Article dormant avec un lot périmé et un lot à risque : chaque DA de stock n'est compté qu'une fois.
		row = _row_with_situation(
			batches=[
				_lot("OLD", 10, "2026-09-01"),
				_lot("L1", 20, "2026-10-25"),
				_lot("L2", 70, "2027-06-01"),
			]
		)
		ia.finalize_items([row], days=30)
		self.assertEqual(row["impacts"]["capital_at_risk"], 3000)
		self.assertEqual(row["impacts"]["tied_capital"], 7000)
		self.assertEqual(sum(row["impacts"].values()), 10000)
		codes = [alert["code"] for alert in row["alerts"]]
		self.assertEqual(sorted(codes), ["dormant", "expired", "expiry"])
		self.assertEqual(row["impact"], row["priority"]["amount"])
		self.assertEqual(row["priority"]["code"], "expired")


class TestLotValuation(unittest.TestCase):
	"""Pilotage > Péremption : valeur du lot, sinon coût de l'entrepôt, sinon fiche article, sinon rien."""

	def lot(self, **values):
		return {"item_code": "A", "warehouse": "Dépôt", "qty": 10, "value": 0, "batchwise": False, **values}

	def test_batchwise_lot_uses_its_own_value(self):
		self.assertEqual(
			stock_sellable.lot_valuation(
				self.lot(batchwise=True, value=730), {("A", "Dépôt"): 50}, {"A": 40}
			),
			(730, "lot"),
		)

	def test_moving_average_lot_uses_the_warehouse_stock_cost(self):
		# Lot non valorisé par lot : la somme de ses écarts de valeur n'est pas sa valeur.
		self.assertEqual(
			stock_sellable.lot_valuation(self.lot(value=999), {("A", "Dépôt"): 50}, {"A": 40}),
			(500, "warehouse"),
		)

	def test_item_cost_is_a_documented_last_resort(self):
		self.assertEqual(stock_sellable.lot_valuation(self.lot(), {}, {"A": 40}), (400, "item"))

	def test_no_known_cost_is_not_a_zero(self):
		self.assertEqual(stock_sellable.lot_valuation(self.lot(), {}, {"A": 0}), (None, None))

	def test_warehouse_rate_is_stock_value_over_quantity_per_warehouse(self):
		rows = [
			frappe._dict(item_code="A", warehouse="Dépôt", actual_qty=10, stock_value=500),
			frappe._dict(item_code="A", warehouse="Camion", actual_qty=0, stock_value=0),
		]
		with patch.object(stock_sellable.frappe, "get_all", return_value=rows):
			self.assertEqual(
				stock_sellable.warehouse_valuation_rates(["A"], ["Dépôt", "Camion"]), {("A", "Dépôt"): 50}
			)

	def test_pilotage_no_longer_shows_a_misleading_zero(self):
		from log import pilotage_ops

		balances = [
			{
				"item_code": "A",
				"batch_no": "L1",
				"warehouse": "Dépôt",
				"qty": 4,
				"expiry_date": "2026-09-20",
				"value": 0,
				"batchwise": False,
			},
			{
				"item_code": "B",
				"batch_no": "L2",
				"warehouse": "Dépôt",
				"qty": 6,
				"expiry_date": "2026-10-20",
				"value": 0,
				"batchwise": False,
			},
		]
		items = [
			frappe._dict(name="A", item_name="Article A", valuation_rate=0),
			frappe._dict(name="B", item_name="Article B", valuation_rate=0),
		]
		with (
			patch.object(pilotage_ops, "_default_company", return_value="CO"),
			patch.object(stock_position, "items_in_stock", return_value={"A", "B"}),
			patch.object(stock_position, "items_with_expiring_batches", return_value={"A", "B"}),
			patch.object(stock_position, "batch_balances", return_value=balances),
			patch.object(pilotage_ops.frappe, "get_all", return_value=items),
			# Fiche article à 0 mais stock valorisé dans l'entrepôt pour A ; rien pour B.
			patch.object(stock_sellable, "warehouse_valuation_rates", return_value={("A", "Dépôt"): 25}),
		):
			result = pilotage_ops._expiry(TODAY)
		by_item = {row["item_code"]: row for row in result["items"]}
		self.assertEqual(by_item["A"]["value"], 100)
		self.assertIsNone(by_item["B"]["value"])
		self.assertEqual(result["buckets"]["expired"], 100)
		self.assertEqual(result["unvalued"], {"lots": 1, "qty": 6})
