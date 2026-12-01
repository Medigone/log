# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

"""Position de stock d'une société : physique, véhicules, réservé, commandes, périmé, disponible, lots.

Lecture partagée par Analyses et Pilotage. Elle réutilise les définitions opérationnelles existantes
sans les modifier :
- dépôts = `receipt_ops._receiving_warehouses` (hors entrepôts véhicules et de transit) ;
- réservations ouvertes et commandes en attente = `log.stock_reservation` (lignes de commande
  brouillon ou validées non clôturées, diminuées de ce qui a quitté le dépôt) ;
- quantités par lot = Stock Ledger (bundles de lots et ancien champ `batch_no`), comme
  `get_available_batches` / `get_stock_ledgers_batches` d'ERPNext, filtrées par société.

Définitions (unité de stock) :
- physique = Bin de tous les entrepôts de la société (véhicules compris) ;
- véhicules = Bin des entrepôts véhicules / transit : marchandise chargée, engagée en livraison ;
- dépôt vendable = physique - véhicules - lots périmés des dépôts ;
- disponible à la vente = dépôt vendable - réservations ouvertes (formule de la saisie de commande,
  `stock_reservation.available_stock`, appliquée à tous les dépôts ; contrairement à elle, les lots
  périmés sont exclus) ;
- disponible net = dépôt vendable - max(commandes en attente, réservations) (même formule que
  `stock_reservation.stock_overview`) : les réservations font partie des commandes, jamais
  retranchées deux fois. La marchandise en préparation n'a pas quitté le dépôt et reste couverte
  par sa réservation : elle n'est pas déduite une seconde fois.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe.utils import flt, getdate

from log.receipt_ops import _receiving_warehouses
from log.stock_reservation import _open_ordered, open_reservations

OPEN_PO_CLOSED_STATUSES = ("Closed", "Completed", "On Hold", "Delivered")


def company_warehouses(company) -> tuple[list[str], set[str]]:
	"""(tous les entrepôts feuilles de la société, entrepôts dépôt) ; le reste = véhicules / transit."""
	leaves = frappe.get_all("Warehouse", filters={"company": company, "is_group": 0}, pluck="name")
	return leaves, set(_receiving_warehouses(company))


def _bins(warehouses, item_codes=None) -> list:
	if not warehouses:
		return []
	conditions, values = "b.warehouse in %(warehouses)s", {"warehouses": tuple(warehouses)}
	if item_codes is not None:
		conditions += " and b.item_code in %(items)s"
		values["items"] = tuple(sorted(item_codes))
	return frappe.db.sql(
		f"""
		select b.item_code, b.warehouse, b.actual_qty
		from `tabBin` b
		where {conditions} and b.actual_qty != 0
		""",
		values,
		as_dict=True,
	)


def batch_balances(company, item_codes) -> list[dict]:
	"""Quantité par (lot, entrepôt) de la société, lots avec DLC, à partir du Stock Ledger.

	Deux sources, comme ERPNext : les bundles de lots (`Serial and Batch Entry`, quantités signées)
	et l'ancien champ `Stock Ledger Entry.batch_no`. Une même écriture n'utilise que l'une des deux.
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return []
	values = {"company": company, "items": tuple(codes)}
	bundled = frappe.db.sql(
		"""
		select sle.item_code, sbe.batch_no, sbe.warehouse, sum(sbe.qty) as qty, b.expiry_date
		from `tabStock Ledger Entry` sle
		join `tabSerial and Batch Entry` sbe on sbe.parent = sle.serial_and_batch_bundle
		join `tabBatch` b on b.name = sbe.batch_no
		where sle.is_cancelled = 0 and sle.company = %(company)s and sle.item_code in %(items)s
			and b.expiry_date is not null
		group by sle.item_code, sbe.batch_no, sbe.warehouse, b.expiry_date
		having sum(sbe.qty) > 0
		""",
		values,
		as_dict=True,
	)
	legacy = frappe.db.sql(
		"""
		select sle.item_code, sle.batch_no, sle.warehouse, sum(sle.actual_qty) as qty, b.expiry_date
		from `tabStock Ledger Entry` sle
		join `tabBatch` b on b.name = sle.batch_no
		where sle.is_cancelled = 0 and sle.company = %(company)s and sle.item_code in %(items)s
			and coalesce(sle.serial_and_batch_bundle, '') = '' and b.expiry_date is not null
		group by sle.item_code, sle.batch_no, sle.warehouse, b.expiry_date
		having sum(sle.actual_qty) > 0
		""",
		values,
		as_dict=True,
	)
	merged: dict[tuple, dict] = {}
	for row in [*bundled, *legacy]:
		key = (row.item_code, row.batch_no, row.warehouse)
		entry = merged.setdefault(
			key,
			{
				"item_code": row.item_code,
				"batch_no": row.batch_no,
				"warehouse": row.warehouse,
				"qty": 0.0,
				"expiry_date": str(getdate(row.expiry_date)),
			},
		)
		entry["qty"] += flt(row.qty)
	return [row for row in merged.values() if row["qty"] > 0]


def items_with_expiring_batches(limit_date) -> set[str]:
	"""Présélection : articles ayant un lot actif dont la DLC tombe avant `limit_date`.

	`Batch.batch_qty` est global (toutes sociétés) : il ne sert qu'à restreindre la lecture,
	les quantités sont ensuite recalculées par société et par entrepôt (`batch_balances`).
	"""
	return set(
		frappe.get_all(
			"Batch",
			filters={"disabled": 0, "batch_qty": [">", 0], "expiry_date": ["<=", limit_date]},
			pluck="item",
			distinct=True,
		)
	)


def open_purchase_orders(company, item_codes) -> dict[str, list[dict]]:
	"""Reste à recevoir des commandes fournisseurs validées (unité de stock), avec date attendue."""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return {}
	rows = frappe.db.sql(
		"""
		select poi.item_code,
			(poi.qty - coalesce(poi.received_qty, 0)) * coalesce(nullif(poi.conversion_factor, 0), 1) as qty,
			coalesce(poi.expected_delivery_date, poi.schedule_date) as expected_date
		from `tabPurchase Order Item` poi
		join `tabPurchase Order` po on po.name = poi.parent
		where po.docstatus = 1 and po.company = %(company)s and po.status not in %(closed)s
			and coalesce(poi.delivered_by_supplier, 0) = 0 and poi.item_code in %(items)s
			and poi.qty > coalesce(poi.received_qty, 0)
		""",
		{"company": company, "items": tuple(codes), "closed": OPEN_PO_CLOSED_STATUSES},
		as_dict=True,
	)
	result: dict[str, list[dict]] = defaultdict(list)
	for row in rows:
		result[row.item_code].append(
			{
				"qty": flt(row.qty),
				"expected_date": str(getdate(row.expected_date)) if row.expected_date else None,
			}
		)
	return dict(result)


def stock_positions(company, item_codes, today, batches=None) -> dict[str, dict]:
	"""Position de stock par article (voir définitions du module).

	`batches` : soldes déjà lus par `batch_balances` (pour ne pas relire l'historique des lots) ;
	à défaut, seuls les articles ayant un lot actif déjà périmé sont relus.
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return {}
	leaves, depots = company_warehouses(company)
	physical: dict[str, float] = defaultdict(float)
	vehicles: dict[str, float] = defaultdict(float)
	for row in _bins(leaves, codes):
		physical[row.item_code] += flt(row.actual_qty)
		if row.warehouse not in depots:
			vehicles[row.item_code] += flt(row.actual_qty)
	reserved = open_reservations(codes)
	ordered: dict[str, float] = defaultdict(float)
	for (code, warehouse), qty in _open_ordered(codes).items():
		if not warehouse or warehouse in depots:
			ordered[code] += qty
	expired: dict[str, float] = defaultdict(float)
	if batches is None:
		batches = batch_balances(company, items_with_expiring_batches(today) & set(codes))
	for row in batches:
		if row["warehouse"] in depots and getdate(row["expiry_date"]) < getdate(today):
			expired[row["item_code"]] += row["qty"]
	return {
		code: position(physical[code], vehicles[code], reserved.get(code), ordered[code], expired[code])
		for code in codes
	}


def position(physical, vehicles, reserved, ordered, expired) -> dict:
	"""Calcul pur des quantités dérivées (voir définitions du module)."""
	physical, vehicles = flt(physical), flt(vehicles)
	reserved, ordered, expired = flt(reserved), flt(ordered), flt(expired)
	depot = physical - vehicles
	sellable = max(depot - expired, 0.0)
	return {
		"physical_qty": round(physical, 3),
		"vehicle_qty": round(vehicles, 3),
		"depot_qty": round(depot, 3),
		"expired_qty": round(expired, 3),
		"reserved_qty": round(reserved, 3),
		"open_order_qty": round(ordered, 3),
		"available_qty": round(sellable - reserved, 3),
		"net_available_qty": round(sellable - max(ordered, reserved), 3),
	}
