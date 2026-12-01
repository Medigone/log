"""Non-régression du stock vendable et des réservations (log.stock_sellable, log.stock_reservation).

Les lectures en base sont simulées : ces tests vérifient les règles métier. Les mêmes scénarios sont
à rejouer sur un site de recette (docs/analyses/RECETTE.md).
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from log import pick_list_ops, stock_reservation, stock_sellable
from log.services import stock_position
from log.tests.db_stub import fake_db

TODAY = "2026-10-05"
WAREHOUSES = {
	"all": {"Dépôt - CO", "Dépôt 2 - CO", "Camion 1 - CO", "Quarantaine - CO"},
	"sellable": {"Dépôt - CO", "Dépôt 2 - CO"},
	"non_sellable": {"Quarantaine - CO"},
	"vehicles": {"Camion 1 - CO"},
}


def _raise_throw(msg, *args, **kwargs):
	raise Exception(str(msg))


def _bin(item, warehouse, qty):
	return frappe._dict(item_code=item, warehouse=warehouse, actual_qty=qty)


def _lot(item, warehouse, qty, expiry, batch="L1"):
	return {"item_code": item, "warehouse": warehouse, "qty": qty, "expiry_date": expiry, "batch_no": batch}


class TestSellableStock(unittest.TestCase):
	def breakdown(self, bins, batches, codes=("A",)):
		with (
			patch.object(stock_sellable, "classify_warehouses", return_value=WAREHOUSES),
			patch.object(stock_sellable, "_bin_rows", return_value=bins) as read_bins,
		):
			result = stock_sellable.stock_breakdown("CO", list(codes), TODAY, batches=batches)
		self.read_bins = read_bins
		return result

	def test_only_expired_batches_means_nothing_sellable(self):
		result = self.breakdown([_bin("A", "Dépôt - CO", 10)], [_lot("A", "Dépôt - CO", 10, "2026-10-01")])[
			"A"
		]
		self.assertEqual((result["physical_qty"], result["expired_qty"], result["sellable_qty"]), (10, 10, 0))

	def test_only_vehicle_stock_means_nothing_sellable(self):
		result = self.breakdown([_bin("A", "Camion 1 - CO", 12)], [])["A"]
		self.assertEqual((result["physical_qty"], result["vehicle_qty"], result["sellable_qty"]), (12, 12, 0))

	def test_mixed_valid_and_expired_batches(self):
		bins = [_bin("A", "Dépôt - CO", 30), _bin("A", "Dépôt 2 - CO", 5)]
		batches = [
			_lot("A", "Dépôt - CO", 10, "2026-10-01", "OLD"),
			_lot("A", "Dépôt - CO", 20, "2027-03-01", "NEW"),
			_lot("A", "Dépôt 2 - CO", 5, "2027-03-01", "NEW"),
		]
		result = self.breakdown(bins, batches)["A"]
		self.assertEqual((result["expired_qty"], result["sellable_qty"]), (10, 25))

	def test_batch_is_sellable_on_its_expiry_day(self):
		result = self.breakdown([_bin("A", "Dépôt - CO", 4)], [_lot("A", "Dépôt - CO", 4, TODAY)])["A"]
		self.assertEqual((result["expired_qty"], result["sellable_qty"]), (0, 4))

	def test_configured_non_sellable_warehouse_is_kept_apart(self):
		result = self.breakdown([_bin("A", "Quarantaine - CO", 7), _bin("A", "Dépôt - CO", 3)], [])["A"]
		self.assertEqual(
			(result["physical_qty"], result["non_sellable_qty"], result["sellable_qty"]), (10, 7, 3)
		)

	def test_goods_back_from_a_vehicle_become_sellable_after_the_stock_movement(self):
		before = self.breakdown([_bin("A", "Camion 1 - CO", 5), _bin("A", "Dépôt - CO", 1)], [])["A"]
		# Retour au dépôt : le transfert enregistré déplace la quantité du Bin véhicule au Bin dépôt.
		after = self.breakdown([_bin("A", "Dépôt - CO", 6)], [])["A"]
		self.assertEqual((before["sellable_qty"], after["sellable_qty"]), (1, 6))
		self.assertEqual(before["physical_qty"], after["physical_qty"])

	def test_company_isolation_reads_only_the_company_warehouses(self):
		self.breakdown([_bin("A", "Dépôt - CO", 1)], [])
		self.assertEqual(self.read_bins.call_args.args[1], WAREHOUSES["all"])
		with patch.object(stock_sellable.frappe, "get_all", return_value=["Dépôt - CO"]) as get_all:
			with (
				patch.object(stock_sellable, "sellable_warehouses", return_value={"Dépôt - CO"}),
				patch.object(stock_sellable, "non_sellable_warehouses", return_value={}),
			):
				stock_sellable.classify_warehouses("CO")
		self.assertEqual(get_all.call_args.kwargs["filters"]["company"], "CO")

	def test_warehouse_sellable_stock_and_non_sellable_warehouse(self):
		db = MagicMock()
		db.get_value.return_value = "CO"
		with (
			fake_db(db),
			patch.object(stock_sellable, "sellable_warehouses", return_value={"Dépôt - CO"}),
			patch.object(
				stock_sellable,
				"_bin_rows",
				return_value=[_bin("A", "Dépôt - CO", 9), _bin("B", "Dépôt - CO", 2)],
			),
			patch.object(stock_sellable, "expired_by_warehouse", return_value={("A", "Dépôt - CO"): 4}),
		):
			self.assertEqual(stock_sellable.sellable_stock(["A", "B"], "Dépôt - CO", TODAY), {"A": 5, "B": 2})
			self.assertEqual(stock_sellable.sellable_stock(["A"], "Quarantaine - CO", TODAY), {"A": 0})

	def test_non_sellable_configuration_is_empty_until_configured(self):
		db = MagicMock()
		db.exists.return_value = False
		with fake_db(db):
			self.assertEqual(stock_sellable.non_sellable_warehouses(), {})


@patch("log.stock_reservation.frappe.throw", side_effect=_raise_throw)
class TestReservationRules(unittest.TestCase):
	"""`allocate_reservations` : l'acquis de la commande est conservé, seul le supplément est contrôlé."""

	def allocate(self, lines, *, available, previous=None, exclude_order=None, consumed=None):
		with (
			patch.object(stock_reservation, "available_stock", return_value=available),
			patch.object(stock_reservation, "_lock_stock") as lock,
		):
			result = stock_reservation.allocate_reservations(
				lines, "Dépôt - CO", exclude_order, consumed, previous
			)
		self.lock = lock
		return result

	def test_new_order_is_capped_by_sellable_availability(self, _throw):
		lines = [{"item_code": "A", "qty": 8, "reserved_qty": None}]
		self.assertEqual(self.allocate(lines, available={"A": 5}), [5])
		with self.assertRaises(Exception) as raised:
			self.allocate([{"item_code": "A", "qty": 8, "reserved_qty": 6}], available={"A": 5})
		self.assertIn("seulement 5 disponible", str(raised.exception))

	def test_administrative_change_keeps_existing_reservation(self, _throw):
		# 10 réservés, lots périmés depuis : le disponible hors commande tombe à 6.
		auto = self.allocate(
			[{"item_code": "A", "qty": 10, "reserved_qty": None}], available={"A": 6}, previous={"A": 10}
		)
		explicit = self.allocate(
			[{"item_code": "A", "qty": 10, "reserved_qty": 10}], available={"A": 6}, previous={"A": 10}
		)
		self.assertEqual((auto, explicit), ([10], [10]))

	def test_reduction_is_always_allowed(self, _throw):
		self.assertEqual(
			self.allocate(
				[{"item_code": "A", "qty": 10, "reserved_qty": 4}], available={"A": 0}, previous={"A": 10}
			),
			[4],
		)

	def test_increase_is_controlled_beyond_the_existing_reservation(self, _throw):
		# Acquis 10, disponible hors commande 12 : 2 de plus au maximum.
		self.assertEqual(
			self.allocate(
				[{"item_code": "A", "qty": 20, "reserved_qty": 12}], available={"A": 12}, previous={"A": 10}
			),
			[12],
		)
		with self.assertRaises(Exception) as raised:
			self.allocate(
				[{"item_code": "A", "qty": 20, "reserved_qty": 13}], available={"A": 12}, previous={"A": 10}
			)
		self.assertIn("seulement 12 disponible", str(raised.exception))
		auto = self.allocate(
			[{"item_code": "A", "qty": 20, "reserved_qty": None}], available={"A": 12}, previous={"A": 10}
		)
		self.assertEqual(auto, [12])

	def test_moving_to_another_item_or_warehouse_is_a_new_commitment(self, _throw):
		# L'acquis porte sur A ; la ligne passe sur B (ou un autre entrepôt : rien d'acquis lu en base).
		with self.assertRaises(Exception):
			self.allocate(
				[{"item_code": "B", "qty": 5, "reserved_qty": 5}], available={"B": 0}, previous={"A": 5}
			)
		self.assertEqual(
			self.allocate(
				[{"item_code": "B", "qty": 5, "reserved_qty": None}], available={"B": 2}, previous={"A": 5}
			),
			[2],
		)

	def test_partially_delivered_line_keeps_its_open_reservation(self, _throw):
		# 10 commandés, 4 sortis, stocké 8 (4 sortis + 4 ouverts) : réenregistrer sans stock disponible.
		line = {"item_code": "A", "qty": 10, "reserved_qty": 8, "so_detail": "SOI-1"}
		self.assertEqual(
			self.allocate([line], available={"A": 0}, previous={"A": 4}, consumed={"SOI-1": 4}), [8]
		)

	def test_existing_reservation_is_read_from_the_saved_order(self, _throw):
		with (
			patch.object(
				stock_reservation, "order_open_reservations", return_value={"A": 10}
			) as read_previous,
			patch.object(stock_reservation, "available_stock", return_value={"A": 0}),
			patch.object(stock_reservation, "_lock_stock"),
		):
			result = stock_reservation.allocate_reservations(
				[{"item_code": "A", "qty": 10, "reserved_qty": None}], "Dépôt - CO", exclude_order="SO-1"
			)
		read_previous.assert_called_once_with("SO-1", "Dépôt - CO", ["A"])
		self.assertEqual(result, [10])

	def test_stock_rows_are_locked_before_reading_availability(self, _throw):
		order = []
		with (
			patch.object(
				stock_reservation, "_lock_stock", side_effect=lambda *a: order.append("lock") or {"A": 7.0}
			),
			patch.object(
				stock_reservation,
				"available_stock",
				side_effect=lambda *a, **k: order.append(("read", k.get("locked_actual"))) or {"A": 5},
			),
		):
			stock_reservation.allocate_reservations(
				[{"item_code": "A", "qty": 1, "reserved_qty": None}], "Dépôt - CO"
			)
		# Le disponible est calculé avec le stock réel lu par la lecture verrouillante.
		self.assertEqual(order, ["lock", ("read", {"A": 7.0})])

	def test_two_simultaneous_reservations_cannot_both_take_the_last_units(self, _throw):
		# Une fois le verrou relâché par la première commande, la seconde relit le disponible restant.
		stock = {"A": 5}

		def available(*_args, **_kwargs):
			return dict(stock)

		with (
			patch.object(stock_reservation, "available_stock", side_effect=available),
			patch.object(stock_reservation, "_lock_stock"),
		):
			first = stock_reservation.allocate_reservations(
				[{"item_code": "A", "qty": 5, "reserved_qty": 5}], "W"
			)
			stock["A"] -= first[0]
			with self.assertRaises(Exception):
				stock_reservation.allocate_reservations(
					[{"item_code": "A", "qty": 5, "reserved_qty": 5}], "W"
				)

	def test_lock_query_uses_for_update_in_a_stable_order(self, _throw):
		db = MagicMock()
		db.sql.return_value = [("A", 12.0)]
		with fake_db(db):
			actual = stock_reservation._lock_stock(["B", "A", "A"], "Dépôt - CO")
		query, values = db.sql.call_args.args
		self.assertIn("for update", query)
		self.assertIn("order by item_code", query)
		self.assertEqual(values["codes"], ["A", "B"])
		# Stock lu par la lecture verrouillante ; un article sans Bin n'a pas de stock.
		self.assertEqual(actual, {"A": 12.0})

	def test_reads_under_the_lock_see_the_latest_committed_reservations(self, _throw):
		# REPEATABLE READ : sous le verrou, réservations et sorties sont relues en lecture verrouillante.
		db = MagicMock()
		db.has_column.return_value = True
		db.sql.side_effect = [[frappe._dict(name="SOI-1", parent="SO-1", item_code="A", reserved=5)], []]
		with (
			fake_db(db),
			patch.object(stock_sellable, "sellable_warehouses", return_value={"Dépôt - CO"}),
			patch.object(stock_sellable, "expired_by_warehouse", return_value={}),
		):
			db.get_value.return_value = "CO"
			result = stock_reservation.available_stock(["A"], "Dépôt - CO", "SO-9", locked_actual={"A": 8.0})
		self.assertEqual(result, {"A": 3.0})
		queries = [call.args[0] for call in db.sql.call_args_list]
		self.assertTrue(all("lock in share mode" in query for query in queries), queries)

	def test_order_reservations_are_scoped_to_the_order_item_and_warehouse(self, _throw):
		db = MagicMock()
		db.has_column.return_value = True
		db.sql.return_value = [frappe._dict(name="SOI-1", item_code="A", reserved=8)]
		with (
			fake_db(db),
			patch.object(stock_reservation, "consumed_qty_by_so_item", return_value={"SOI-1": 3}),
		):
			result = stock_reservation.order_open_reservations("SO-1", "Dépôt - CO", ["A"])
		query, values = db.sql.call_args.args
		self.assertIn("so.name = %(order)s", query)
		self.assertIn("= %(warehouse)s", query)
		self.assertEqual(
			(values["order"], values["warehouse"], values["codes"]), ("SO-1", "Dépôt - CO", ["A"])
		)
		self.assertEqual(result, {"A": 5})


class TestAvailability(unittest.TestCase):
	@patch("log.stock_reservation.open_reservations", return_value={"A": 3})
	@patch("log.stock_reservation.sellable_stock", return_value={"A": 5})
	def test_reservation_uncovered_after_expiry_gives_a_negative_availability(self, _sellable, _reserved):
		# 8 en stock dont 3 périmés : vendable 5, autres commandes 3 -> 2 ; aucune réservation annulée.
		self.assertEqual(stock_reservation.available_stock(["A"], "Dépôt - CO"), {"A": 2})

	@patch("log.stock_reservation._open_ordered", return_value={("A", "Dépôt - CO"): 6})
	@patch("log.stock_reservation.open_reservations", return_value={"A": 4})
	@patch("log.stock_reservation.sellable_stock", return_value={"A": 5})
	@patch("log.stock_reservation.actual_stock", return_value={"A": 8})
	def test_stock_overview_keeps_physical_and_sellable_apart(self, *_mocks):
		overview = stock_reservation.stock_overview(["A"], "Dépôt - CO")["A"]
		self.assertEqual((overview["actual_qty"], overview["sellable_qty"], overview["net_qty"]), (8, 5, -1))


class TestPreparationControl(unittest.TestCase):
	def test_pick_list_control_uses_sellable_company_stock(self):
		with patch("log.stock_sellable.company_sellable_qty", return_value={"A": 0}) as sellable:
			self.assertEqual(pick_list_ops._company_available_qty({"A"}, "CO"), {"A": 0})
		sellable.assert_called_once_with({"A"}, "CO")

	def test_shortage_message_explains_expired_and_vehicle_stock(self):
		breakdown = {"A": {"expired_qty": 3, "vehicle_qty": 5, "non_sellable_qty": 0, "sellable_qty": 0}}
		with patch("log.stock_sellable.stock_breakdown", return_value=breakdown):
			hints = pick_list_ops._unsellable_hint({"A"}, "CO")
		self.assertIn("3 en lots périmés", hints["A"])
		self.assertIn("5 chargé(s) en véhicule", hints["A"])

	def test_partial_preparation_is_not_deducted_twice(self):
		# 10 commandés, réservés, 6 prélevés (encore au dépôt) : engagement 10, vendable 10 -> net 0, pas -6.
		line = stock_reservation.line_commitments(
			[{"name": "SOI-1", "item_code": "A", "qty": 10, "reserved": 10, "delivery_date": None}], {}
		)
		position = stock_position.position({"physical_qty": 10, "sellable_qty": 10}, line)
		self.assertEqual(position["net_available_qty"], 0)


class TestUncoveredReservations(unittest.TestCase):
	def test_reservations_left_uncovered_after_expiry(self):
		lines = [
			{
				"item_code": "A",
				"item_name": "Lait",
				"warehouse": "Dépôt - CO",
				"parent": "SO-1",
				"customer": "C1",
				"open_qty": 4,
				"delivery_date": "2026-10-10",
			},
			{
				"item_code": "A",
				"item_name": "Lait",
				"warehouse": "Dépôt - CO",
				"parent": "SO-2",
				"customer": "C2",
				"open_qty": 2,
				"delivery_date": "2026-10-08",
			},
			{
				"item_code": "B",
				"item_name": "Savon",
				"warehouse": "Dépôt - CO",
				"parent": "SO-3",
				"customer": "C3",
				"open_qty": 1,
				"delivery_date": None,
			},
		]
		actual = {("A", "Dépôt - CO"): 10, ("B", "Dépôt - CO"): 5}
		expired = {("A", "Dépôt - CO"): 8}
		rows = stock_sellable.coverage_rows(lines, actual, expired, {"Dépôt - CO"})
		self.assertEqual(len(rows), 1)
		row = rows[0]
		self.assertEqual(
			(
				row["physical_qty"],
				row["expired_qty"],
				row["sellable_qty"],
				row["reserved_qty"],
				row["deficit_qty"],
			),
			(10, 8, 2, 6, 4),
		)
		self.assertEqual([order["order"] for order in row["orders"]], ["SO-2", "SO-1"])

	def test_reservation_on_a_non_sellable_warehouse_is_fully_uncovered(self):
		lines = [{"item_code": "A", "warehouse": "Quarantaine - CO", "parent": "SO-1", "open_qty": 3}]
		rows = stock_sellable.coverage_rows(lines, {("A", "Quarantaine - CO"): 3}, {}, {"Dépôt - CO"})
		self.assertEqual(
			(rows[0]["sellable_qty"], rows[0]["deficit_qty"], rows[0]["warehouse_sellable"]), (0, 3, False)
		)

	def test_report_reads_only_the_company_and_changes_nothing(self):
		db = MagicMock()
		db.has_column.return_value = True
		db.sql.return_value = [
			frappe._dict(
				name="SOI-1",
				parent="SO-1",
				customer="C1",
				customer_name="Client",
				item_code="A",
				item_name="Lait",
				warehouse="Dépôt - CO",
				reserved=5,
				delivery_date=None,
			)
		]
		with (
			fake_db(db),
			patch.object(stock_reservation, "consumed_qty_by_so_item", return_value={}),
			patch.object(stock_sellable, "_bin_rows", return_value=[_bin("A", "Dépôt - CO", 5)]),
			patch.object(stock_sellable, "expired_by_warehouse", return_value={("A", "Dépôt - CO"): 5}),
			patch.object(stock_sellable, "sellable_warehouses", return_value={"Dépôt - CO"}),
		):
			rows = stock_sellable.uncovered_reservations("CO", TODAY)
		query, values = db.sql.call_args.args
		self.assertIn("so.company = %(company)s", query)
		self.assertTrue(query.strip().lower().startswith("select"))
		self.assertEqual(values["company"], "CO")
		self.assertEqual(rows[0]["deficit_qty"], 5)
		db.set_value.assert_not_called()
		db.commit.assert_not_called()


if __name__ == "__main__":
	unittest.main()
