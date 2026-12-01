import unittest
from datetime import date

from log.services import pilotage as pl
from log.tests.db_stub import fake_db

TODAY = date(2026, 10, 5)


class TestCash(unittest.TestCase):
	def test_daily_series_fills_empty_days(self):
		series = pl.daily_series(
			[{"date": "2026-10-02", "amount": 50}, {"date": "2026-10-02", "amount": 25}],
			"2026-10-01",
			"2026-10-03",
		)
		self.assertEqual([row["amount"] for row in series], [0, 75, 0])

	def test_forecast_weeks(self):
		buckets = pl.forecast_weeks(
			[
				{"due_date": "2026-09-30", "outstanding_amount": 100},
				{"due_date": "2026-10-06", "outstanding_amount": 40},
			],
			[{"due_date": "2026-10-13", "amount": 60}, {"due_date": "2026-12-01", "amount": 999}],
			TODAY,
		)
		self.assertEqual(buckets[0]["total"], 100)  # échu
		self.assertEqual(buckets[1]["invoices"], 40)  # S+1
		self.assertEqual(buckets[2]["orders"], 60)  # S+2
		self.assertEqual(sum(bucket["total"] for bucket in buckets), 200)  # au-delà de l'horizon ignoré


class TestExpiry(unittest.TestCase):
	def test_each_batch_lands_in_its_own_bucket(self):
		result = pl.expiry_exposure(
			[
				{"item": "LAIT", "item_name": "Lait", "qty": 2, "value": 100, "expiry_date": "2026-09-30"},
				{"item": "LAIT", "item_name": "Lait", "qty": 5, "value": 500, "expiry_date": "2026-10-20"},
				{"item": "VITC", "item_name": "Vitamine C", "qty": 4, "value": 80, "expiry_date": "2026-12-20"},
			],
			TODAY,
		)
		self.assertEqual(result["buckets"], {"expired": 100, "d30": 500, "d60": 0, "d90": 80})
		lait = result["items"][0]
		self.assertEqual((lait["item_code"], lait["qty"], lait["value"], lait["days"]), ("LAIT", 7, 600, -5))
		self.assertEqual(result["items"][1]["item_code"], "VITC")

	def test_unvalued_lots_are_kept_apart_and_estimates_flagged(self):
		result = pl.expiry_exposure(
			[
				{"item": "LAIT", "qty": 2, "value": None, "expiry_date": "2026-09-30"},
				{
					"item": "LAIT",
					"qty": 5,
					"value": 500,
					"value_source": "warehouse",
					"expiry_date": "2026-10-20",
				},
				{"item": "VITC", "qty": 4, "value": None, "expiry_date": "2026-12-20"},
				{"item": "SAVON", "qty": 1, "value": 30, "value_source": "item", "expiry_date": "2026-12-01"},
			],
			TODAY,
		)
		self.assertEqual(result["buckets"], {"expired": 0, "d30": 500, "d60": 30, "d90": 0})
		self.assertEqual(result["unvalued"], {"lots": 2, "qty": 6})
		items = {row["item_code"]: row for row in result["items"]}
		self.assertEqual((items["LAIT"]["value"], items["LAIT"]["unvalued_qty"]), (500, 2))
		self.assertIsNone(items["VITC"]["value"])
		self.assertTrue(items["SAVON"]["estimated"])


class TestDelivery(unittest.TestCase):
	def test_outcomes_and_first_attempt(self):
		result = pl.delivery_outcomes(
			[
				{"status": "Livré", "attempts": 1},
				{"status": "Livré", "attempts": 2},
				{"status": "Non Livré", "reasons": ["Client absent"]},
				{"status": "Partiellement Livré", "reasons": ["Client absent", "Refus client"]},
				{"status": "Annulé"},
			]
		)
		self.assertEqual(result["closed"], 4)
		self.assertEqual(result["success_rate"], 0.5)
		self.assertEqual(result["first_attempt_rate"], 0.25)
		self.assertEqual(result["reasons"][0], {"reason": "Client absent", "count": 2})

	def test_attempt_numbers_count_redelivery_of_same_order(self):
		numbers = pl.attempt_numbers(
			[
				{"order": "SO-1", "name": "DN-2", "date": "2026-10-02"},
				{"order": "SO-1", "name": "DN-1", "date": "2026-10-01"},
				{"order": "SO-2", "name": "DN-3", "date": "2026-10-01"},
				{"order": None, "name": "DN-4", "date": "2026-10-01"},
			]
		)
		self.assertEqual(numbers, {"DN-1": 1, "DN-2": 2, "DN-3": 1})

	def test_duration_stats(self):
		self.assertEqual(pl.duration_stats([1, 2, 3, 10])["median"], 2.5)
		self.assertEqual(pl.duration_stats([])["average"], None)


class TestCustomers(unittest.TestCase):
	def test_regular_customer_gone_silent(self):
		rows = [
			# Commande tous les 10 jours, silencieux depuis 40 jours : à risque.
			{
				"customer": "A",
				"orders": 4,
				"first_order": "2026-07-27",
				"last_order": "2026-08-26",
				"revenue": 500,
			},
			# Même rythme, dernière commande il y a 5 jours : actif.
			{
				"customer": "B",
				"orders": 4,
				"first_order": "2026-09-01",
				"last_order": "2026-09-30",
				"revenue": 900,
			},
			# Trop peu de commandes pour juger.
			{
				"customer": "C",
				"orders": 2,
				"first_order": "2026-01-01",
				"last_order": "2026-02-01",
				"revenue": 100,
			},
		]
		result = pl.customers_at_risk(rows, TODAY)
		self.assertEqual([row["customer"] for row in result], ["A"])
		self.assertEqual(result[0]["days_silent"], 40)

	def test_funnel(self):
		result = pl.funnel(
			[
				{"campaign": "C1", "title": "Été", "event_type": "view_promotion", "count": 100},
				{"campaign": "C1", "event_type": "select_promotion", "count": 10},
				{"campaign": "C1", "event_type": "add_to_cart", "count": 4},
			]
		)
		self.assertEqual((result[0]["click_rate"], result[0]["cart_rate"]), (0.1, 0.04))


class TestObjectives(unittest.TestCase):
	def test_projection(self):
		result = pl.objective_progress(310, 1000, "2026-10-01", date(2026, 10, 10))
		self.assertEqual(result["progress"], 0.31)
		self.assertEqual(result["projection"], 961)
		self.assertEqual(result["expected_progress"], round(10 / 31, 4))

	def test_without_target(self):
		self.assertIsNone(pl.objective_progress(100, None, "2026-10-01", TODAY)["progress"])


def _line(name, stock_qty, reserved, *, parent="SO-1", factor=1, rate=100):
	return {
		"name": name,
		"parent": parent,
		"stock_qty": stock_qty,
		"reserved": reserved,
		"conversion_factor": factor,
		"base_net_rate": rate,
	}


class TestUnreservedShortage(unittest.TestCase):
	def test_partially_delivered_line_counts_its_unreserved_rest(self):
		# 10 commandés, 4 livrés, réservation stockée 8 (= 4 sortis + 4 ouverts) : il manque 2.
		result = pl.unreserved_shortage([_line("L1", 10, 8)], {"L1": 4})
		self.assertEqual(result, {"lines": 1, "orders": 1, "value": 200})

	def test_fully_covered_line_is_not_a_shortage(self):
		self.assertEqual(pl.unreserved_shortage([_line("L1", 10, 10)], {"L1": 4})["lines"], 0)

	def test_delivered_quantity_without_reservation_is_not_missing(self):
		# Ligne livrée (ou chargée) sans réservation préalable : rien ne reste à couvrir.
		self.assertEqual(pl.unreserved_shortage([_line("L1", 10, 0)], {"L1": 10})["lines"], 0)
		partial = pl.unreserved_shortage([_line("L1", 10, 0)], {"L1": 6})
		self.assertEqual(partial["value"], 400)

	def test_value_uses_the_sales_unit(self):
		# Carton de 12 à 1 200 DA : 24 unités manquantes = 2 cartons = 2 400 DA.
		result = pl.unreserved_shortage([_line("L1", 36, 12, factor=12, rate=1200)], {})
		self.assertEqual(result["value"], 2400)
		# Facteur inférieur à 1 (unité de vente plus petite que l'unité de stock).
		small = pl.unreserved_shortage([_line("L1", 1, 0, factor=0.5, rate=10)], {})
		self.assertEqual(small["value"], 20)

	def test_orders_are_counted_once(self):
		lines = [_line("L1", 5, 0), _line("L2", 5, 0), _line("L3", 5, 0, parent="SO-2")]
		self.assertEqual(pl.unreserved_shortage(lines, {})["orders"], 2)


class TestUnreservedShortageQuery(unittest.TestCase):
	def test_query_uses_reservation_scope_and_consumed_quantities(self):
		from unittest.mock import MagicMock, patch

		import frappe

		from log import pilotage_ops, stock_reservation

		db = MagicMock()
		db.has_column.return_value = True
		db.sql.return_value = [
			frappe._dict(
				name="L1", parent="SO-1", stock_qty=10, conversion_factor=1, base_net_rate=100, reserved=8
			)
		]
		with (
			fake_db(db),
			patch.object(stock_reservation, "consumed_qty_by_so_item", return_value={"L1": 4}) as consumed,
		):
			result = pilotage_ops._unreserved_shortage("CO")
		query, values = db.sql.call_args.args
		self.assertIn("< soi.stock_qty", query)
		self.assertNotIn("delivered_qty", query)
		self.assertEqual(values["closed"], stock_reservation.CLOSED_ORDER_STATUSES)
		self.assertEqual(list(consumed.call_args.args[0]), ["L1"])
		self.assertEqual(result, {"lines": 1, "orders": 1, "value": 200})

	def test_missing_reservation_field_means_no_shortage(self):
		from unittest.mock import MagicMock

		from log import pilotage_ops

		db = MagicMock()
		db.has_column.return_value = False
		with fake_db(db):
			self.assertEqual(pilotage_ops._unreserved_shortage("CO"), {"lines": 0, "orders": 0, "value": 0.0})
		db.sql.assert_not_called()
