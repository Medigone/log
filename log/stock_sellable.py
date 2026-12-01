# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

"""Stock vendable : source unique pour la vente, la réservation, la préparation, le catalogue,
Pilotage et Analyses.

- Stock physique : Bin, toutes quantités présentes (valorisation comptable inchangée).
- Stock vendable d'un entrepôt : physique - lots périmés de cet entrepôt, et 0 si l'entrepôt n'est
  pas commercialisable. Un entrepôt est commercialisable s'il est un dépôt de vente
  (`receipt_ops._receiving_warehouses` : feuille, actif, ni véhicule ni transit) et s'il n'est pas
  déclaré non commercialisable dans `Parametres Livraison` (quarantaine, marchandise endommagée,
  retour à contrôler…). Un lot reste vendable le jour de sa DLC (`utils.batches.is_expired`).
- Le stock chargé en véhicule n'est jamais vendable : il ne le redevient qu'une fois revenu au
  dépôt par un mouvement de stock (Bin du dépôt).

Le disponible commercial (vendable - réservations) et le disponible net analytique (vendable -
engagements par ligne) restent calculés par leurs modules respectifs, à partir de ce vendable.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe.utils import flt, getdate, nowdate

from log.utils.batches import batch_balances, items_with_expiring_batches

SETTINGS_DOCTYPE = "Parametres Livraison"
NON_SELLABLE_FIELD = "entrepots_non_vendables"
NON_SELLABLE_DOCTYPE = "Entrepot Non Vendable"


def non_sellable_warehouses() -> dict[str, str]:
	"""Entrepôts déclarés non commercialisables, avec leur motif (vide tant que rien n'est configuré)."""
	if not frappe.db.exists("DocType", NON_SELLABLE_DOCTYPE):
		return {}
	rows = frappe.get_all(
		NON_SELLABLE_DOCTYPE,
		filters={"parenttype": SETTINGS_DOCTYPE, "parentfield": NON_SELLABLE_FIELD},
		fields=["entrepot", "motif"],
	)
	return {row.entrepot: row.motif for row in rows if row.entrepot}


def sellable_warehouses(company) -> set[str]:
	"""Dépôts de vente de la société, hors entrepôts déclarés non commercialisables."""
	from log.receipt_ops import _receiving_warehouses

	return set(_receiving_warehouses(company)) - set(non_sellable_warehouses())


def classify_warehouses(company) -> dict[str, set[str]]:
	"""Entrepôts feuilles de la société : vendables, non commercialisables, et véhicules / transit
	(tout le reste : entrepôts véhicules, de transit ou désactivés)."""
	leaves = set(frappe.get_all("Warehouse", filters={"company": company, "is_group": 0}, pluck="name"))
	sellable = sellable_warehouses(company) & leaves
	blocked = set(non_sellable_warehouses()) & leaves
	return {
		"all": leaves,
		"sellable": sellable,
		"non_sellable": blocked,
		"vehicles": leaves - sellable - blocked,
	}


def expired_by_warehouse(company, item_codes, today=None, batches=None) -> dict[tuple[str, str], float]:
	"""Quantité de lots périmés par (article, entrepôt), d'après les soldes de lots de la société."""
	today = getdate(today or nowdate())
	if batches is None:
		batches = batch_balances(company, items_with_expiring_batches(today, item_codes))
	result: dict[tuple[str, str], float] = defaultdict(float)
	for row in batches:
		if getdate(row["expiry_date"]) < today:
			result[(row["item_code"], row["warehouse"])] += flt(row["qty"])
	return dict(result)


def warehouse_sellable(actual, expired) -> float:
	"""Vendable d'un entrepôt commercialisable : physique - périmé, jamais négatif."""
	return max(flt(actual) - flt(expired), 0.0)


def _bin_rows(item_codes, warehouses) -> list:
	codes = sorted({code for code in item_codes if code})
	if not codes or not warehouses:
		return []
	return frappe.get_all(
		"Bin",
		filters={"item_code": ["in", codes], "warehouse": ["in", sorted(warehouses)]},
		fields=["item_code", "warehouse", "actual_qty"],
	)


def sellable_stock(item_codes, warehouse, today=None) -> dict[str, float]:
	"""Stock vendable par article dans un entrepôt (0 si l'entrepôt n'est pas commercialisable)."""
	codes = sorted({code for code in item_codes if code})
	if not codes or not warehouse:
		return {}
	company = frappe.db.get_value("Warehouse", warehouse, "company")
	if not company or warehouse not in sellable_warehouses(company):
		return dict.fromkeys(codes, 0.0)
	actual = {row.item_code: flt(row.actual_qty) for row in _bin_rows(codes, [warehouse])}
	expired = expired_by_warehouse(company, codes, today)
	return {code: warehouse_sellable(actual.get(code), expired.get((code, warehouse))) for code in codes}


def sellable_from_actual(item_codes, warehouse, actual, today=None) -> dict[str, float]:
	"""Vendable d'un entrepôt à partir d'un stock réel déjà lu (par exemple sous verrou)."""
	codes = sorted({code for code in item_codes if code})
	if not codes or not warehouse:
		return {}
	company = frappe.db.get_value("Warehouse", warehouse, "company")
	if not company or warehouse not in sellable_warehouses(company):
		return dict.fromkeys(codes, 0.0)
	expired = expired_by_warehouse(company, codes, today)
	return {code: warehouse_sellable(actual.get(code), expired.get((code, warehouse))) for code in codes}


def stock_breakdown(company, item_codes, today=None, batches=None) -> dict[str, dict]:
	"""Par article, pour la société : physique, véhicules, non commercialisable, périmé et vendable.

	`batches` : soldes de lots déjà lus par `batch_balances` (évite une seconde lecture).
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return {}
	warehouses = classify_warehouses(company)
	expired = expired_by_warehouse(company, codes, today, batches)
	result = {
		code: {
			"physical_qty": 0.0,
			"vehicle_qty": 0.0,
			"non_sellable_qty": 0.0,
			"expired_qty": 0.0,
			"sellable_qty": 0.0,
		}
		for code in codes
	}
	for row in _bin_rows(codes, warehouses["all"]):
		entry, qty = result[row.item_code], flt(row.actual_qty)
		entry["physical_qty"] += qty
		if row.warehouse in warehouses["sellable"]:
			lost = min(max(qty, 0.0), expired.get((row.item_code, row.warehouse), 0.0))
			entry["expired_qty"] += lost
			entry["sellable_qty"] += warehouse_sellable(qty, lost)
		elif row.warehouse in warehouses["non_sellable"]:
			entry["non_sellable_qty"] += qty
		else:
			entry["vehicle_qty"] += qty
	return {code: {key: round(value, 6) for key, value in entry.items()} for code, entry in result.items()}


def company_sellable_qty(item_codes, company, today=None) -> dict[str, float]:
	"""Stock vendable total de la société par article (contrôle de création des listes de préparation)."""
	return {
		code: entry["sellable_qty"] for code, entry in stock_breakdown(company, item_codes, today).items()
	}


# --- Valorisation des lots ---------------------------------------------------------------------------

VALUATION_SOURCES = ("lot", "warehouse", "item")


def warehouse_valuation_rates(item_codes, warehouses) -> dict[tuple[str, str], float]:
	"""Coût unitaire du stock par (article, entrepôt) : valeur / quantité du Bin (moyenne pondérée)."""
	rows = frappe.get_all(
		"Bin",
		filters={
			"item_code": ["in", sorted(set(item_codes)) or [""]],
			"warehouse": ["in", sorted(set(warehouses)) or [""]],
		},
		fields=["item_code", "warehouse", "actual_qty", "stock_value"],
	)
	return {
		(row.item_code, row.warehouse): flt(row.stock_value) / flt(row.actual_qty)
		for row in rows
		if flt(row.actual_qty) > 0 and flt(row.stock_value) > 0
	}


def lot_valuation(lot, warehouse_rates, item_rates) -> tuple[float | None, str | None]:
	"""(valeur, source) d'un solde de lot, dans l'ordre de fiabilité :

	1. `lot` : valeur réelle du lot (somme des écarts de valeur), si le lot est valorisé par lot ;
	2. `warehouse` : coût unitaire du stock de l'article dans l'entrepôt du lot (Bin) ;
	3. `item` : valorisation de la fiche article, en dernier recours (estimation) ;
	sinon (None, None) : non estimable, jamais un montant nul trompeur.
	"""
	qty = flt(lot.get("qty"))
	if lot.get("batchwise") and flt(lot.get("value")) > 0:
		return round(flt(lot["value"]), 2), "lot"
	rate = flt(warehouse_rates.get((lot.get("item_code"), lot.get("warehouse"))))
	if rate > 0:
		return round(qty * rate, 2), "warehouse"
	rate = flt(item_rates.get(lot.get("item_code")))
	if rate > 0:
		return round(qty * rate, 2), "item"
	return None, None


# --- Réservations non couvertes (rapport en lecture seule) ----------------------------------------


def _open_reservation_lines(company) -> list[dict]:
	"""Lignes de commande de la société avec une réservation encore ouverte (stockée - sortie)."""
	from log.stock_reservation import (
		CLOSED_ORDER_STATUSES,
		RESERVED_FIELD,
		_has_reservation_field,
		consumed_qty_by_so_item,
	)

	if not _has_reservation_field():
		return []
	rows = frappe.db.sql(
		f"""
		select soi.name, soi.parent, so.customer, so.customer_name, soi.item_code, soi.item_name,
			ifnull(nullif(soi.warehouse, ''), so.set_warehouse) as warehouse,
			soi.`{RESERVED_FIELD}` as reserved, coalesce(soi.delivery_date, so.delivery_date) as delivery_date
		from `tabSales Order Item` soi
		inner join `tabSales Order` so on so.name = soi.parent
		where so.company = %(company)s and so.docstatus < 2 and so.status not in %(closed)s
			and ifnull(soi.`{RESERVED_FIELD}`, 0) > 0
		""",
		{"company": company, "closed": CLOSED_ORDER_STATUSES},
		as_dict=True,
	)
	consumed = consumed_qty_by_so_item(row.name for row in rows)
	result = []
	for row in rows:
		open_qty = flt(row.reserved) - consumed.get(row.name, 0.0)
		if open_qty > 1e-9:
			result.append({**row, "open_qty": open_qty})
	return result


def coverage_rows(lines, actual, expired, sellable_warehouses) -> list[dict]:
	"""Calcul pur : par (article, entrepôt), réservations ouvertes face au stock vendable.

	`actual` et `expired` sont indexés par (article, entrepôt). Le déficit vaut
	max(0, réservations ouvertes - vendable) ; seules les lignes en déficit sont renvoyées.
	"""
	groups: dict[tuple[str, str], dict] = {}
	for line in lines:
		key = (line["item_code"], line.get("warehouse") or "")
		group = groups.setdefault(
			key,
			{
				"item_code": key[0],
				"item_name": line.get("item_name") or key[0],
				"warehouse": key[1],
				"orders": [],
			},
		)
		group["orders"].append(
			{
				"order": line.get("parent"),
				"customer": line.get("customer_name") or line.get("customer"),
				"reserved_qty": round(flt(line["open_qty"]), 3),
				"delivery_date": str(line["delivery_date"])[:10] if line.get("delivery_date") else None,
			}
		)
	result = []
	for key, group in groups.items():
		physical = flt(actual.get(key))
		lost = min(max(physical, 0.0), flt(expired.get(key)))
		sellable = warehouse_sellable(physical, lost) if key[1] in sellable_warehouses else 0.0
		reserved = sum(order["reserved_qty"] for order in group["orders"])
		deficit = reserved - sellable
		if deficit <= 1e-9:
			continue
		group["orders"].sort(key=lambda order: (order["delivery_date"] or "9999-12-31", order["order"] or ""))
		result.append(
			{
				**group,
				"physical_qty": round(physical, 3),
				"expired_qty": round(lost, 3),
				"sellable_qty": round(sellable, 3),
				"reserved_qty": round(reserved, 3),
				"deficit_qty": round(deficit, 3),
				"warehouse_sellable": key[1] in sellable_warehouses,
			}
		)
	return sorted(result, key=lambda row: (-row["deficit_qty"], row["item_code"], row["warehouse"]))


def uncovered_reservations(company, today=None) -> list[dict]:
	"""Réservations ouvertes que le stock vendable de leur entrepôt ne couvre plus (aucune modification)."""
	lines = _open_reservation_lines(company)
	if not lines:
		return []
	codes = {line["item_code"] for line in lines}
	warehouses = {line["warehouse"] for line in lines if line.get("warehouse")}
	actual = {(row.item_code, row.warehouse): flt(row.actual_qty) for row in _bin_rows(codes, warehouses)}
	expired = expired_by_warehouse(company, codes, today)
	return coverage_rows(lines, actual, expired, sellable_warehouses(company))
