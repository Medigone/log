# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

"""Position de stock d'une société : physique, véhicules, engagements, périmé, disponible, lots.

Lecture partagée par Analyses et Pilotage. Elle réutilise les définitions opérationnelles existantes
sans les modifier :
- dépôts = `receipt_ops._receiving_warehouses` (hors entrepôts véhicules et de transit) ;
- engagements = `stock_reservation.open_commitment_lines` : lignes de commande brouillon ou validées
  non clôturées de la société, sur ses dépôts, diminuées de ce qui a quitté le dépôt ;
- quantités par lot = Stock Ledger (bundles de lots et ancien champ `batch_no`), comme
  `get_auto_batch_nos` d'ERPNext, filtrées par société.

Définitions (unité de stock) :
- physique = Bin de tous les entrepôts de la société (véhicules compris) ;
- véhicules = Bin des entrepôts véhicules / transit : marchandise chargée, engagée en livraison ;
- vendable = `log.stock_sellable` : dépôts commercialisables, lots périmés exclus (les entrepôts
  déclarés non commercialisables sont comptés à part) ;
- disponible à la vente = vendable - réservations ouvertes (formule de la saisie de commande,
  `stock_reservation.available_stock`, appliquée à tous les dépôts ; contrairement à elle, les lots
  périmés sont exclus) ;
- disponible net = vendable - Σ engagements par ligne, où l'engagement d'une ligne vaut
  max(reste à sortir, réservation ouverte). Calculé ligne par ligne, il ne compte jamais deux fois
  une réservation et ne compense pas une commande par une autre. La marchandise en préparation n'a
  pas quitté le dépôt et reste couverte par son engagement : elle n'est pas déduite une seconde fois.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe.utils import flt, getdate

from log.receipt_ops import _receiving_warehouses
from log.stock_reservation import open_commitment_lines
from log.stock_sellable import classify_warehouses, stock_breakdown

# Lecture des lots : déplacée dans `log.utils.batches` (source unique), réexportée pour Pilotage.
from log.utils.batches import batch_balances as batch_balances
from log.utils.batches import items_with_expiring_batches as items_with_expiring_batches
from log.utils.batches import merge_batch_movements as merge_batch_movements

OPEN_PO_CLOSED_STATUSES = ("Closed", "Completed", "On Hold", "Delivered")


def company_warehouses(company) -> tuple[list[str], set[str]]:
	"""(tous les entrepôts feuilles de la société, entrepôts vendables) — cf. `log.stock_sellable`."""
	warehouses = classify_warehouses(company)
	return sorted(warehouses["all"]), warehouses["sellable"]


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


def items_in_stock(company) -> set[str]:
	"""Articles ayant une quantité positive dans au moins un entrepôt de la société."""
	leaves, _depots = company_warehouses(company)
	return {row.item_code for row in _bins(leaves) if flt(row.actual_qty) > 0}


def open_purchase_orders(company, item_codes, depots=None) -> dict[str, list[dict]]:
	"""Reste à recevoir des commandes fournisseurs validées (unité de stock), par article.

	Chaque réception porte sa date attendue (date de livraison prévue, sinon date requise) et
	`sellable_warehouse` : faux si l'entrepôt cible n'est pas un dépôt de vente (`depots`). Le
	classement daté / en retard / sans date / hors horizon est fait par `analytics_decisions`.
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return {}
	rows = frappe.db.sql(
		"""
		select poi.item_code, poi.parent, coalesce(nullif(poi.warehouse, ''), po.set_warehouse) as warehouse,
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
				"order": row.parent,
				"qty": flt(row.qty),
				"expected_date": str(getdate(row.expected_date)) if row.expected_date else None,
				"warehouse": row.warehouse,
				"sellable_warehouse": depots is None or not row.warehouse or row.warehouse in depots,
			}
		)
	return dict(result)


def batch_assignments(so_details) -> dict[str, list[dict]]:
	"""Lots déjà affectés aux lignes de commande par les listes de préparation non annulées.

	Quantité affectée = quantité prélevée si renseignée, sinon prévue (unité de stock). Les listes
	déjà converties en BL sont neutralisées par l'engagement de la ligne (plafond appliqué ensuite).
	"""
	names = sorted({name for name in so_details if name})
	if not names:
		return {}
	rows = frappe.db.sql(
		"""
		select pli.sales_order_item, pli.batch_no, pli.warehouse,
			sum(if(ifnull(pli.picked_qty, 0) > 0, pli.picked_qty, pli.stock_qty)) as qty
		from `tabPick List Item` pli
		join `tabPick List` pl on pl.name = pli.parent
		where pl.docstatus < 2 and pli.sales_order_item in %(names)s and coalesce(pli.batch_no, '') != ''
		group by pli.sales_order_item, pli.batch_no, pli.warehouse
		""",
		{"names": tuple(names)},
		as_dict=True,
	)
	result: dict[str, list[dict]] = defaultdict(list)
	for row in rows:
		result[row.sales_order_item].append(
			{"batch_no": row.batch_no, "warehouse": row.warehouse, "qty": flt(row.qty)}
		)
	return dict(result)


def stock_positions(company, item_codes, today, batches=None) -> dict[str, dict]:
	"""Position de stock par article (voir définitions du module), avec ses lignes d'engagement.

	Physique, véhicules, non commercialisable, périmé et vendable viennent de
	`stock_sellable.stock_breakdown` (source unique). `batches` : soldes déjà lus par `batch_balances`.
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return {}
	breakdown = stock_breakdown(company, codes, today, batches)
	commitments: dict[str, list[dict]] = defaultdict(list)
	for line in open_commitment_lines(company, set(_receiving_warehouses(company)), codes):
		commitments[line["item_code"]].append(line)
	return {
		code: {
			**position(breakdown[code], commitments.get(code, [])),
			"commitment_lines": commitments.get(code, []),
		}
		for code in codes
	}


def position(stock: dict, commitment_lines) -> dict:
	"""Calcul pur des quantités dérivées, à partir d'une ligne de `stock_breakdown`."""
	physical, vehicles = flt(stock.get("physical_qty")), flt(stock.get("vehicle_qty"))
	sellable = flt(stock.get("sellable_qty"))
	reserved = sum(flt(line["reserved"]) for line in commitment_lines)
	ordered = sum(flt(line["ordered"]) for line in commitment_lines)
	committed = sum(flt(line["committed"]) for line in commitment_lines)
	return {
		"physical_qty": round(physical, 3),
		"vehicle_qty": round(vehicles, 3),
		"non_sellable_qty": round(flt(stock.get("non_sellable_qty")), 3),
		"depot_qty": round(physical - vehicles, 3),
		"expired_qty": round(flt(stock.get("expired_qty")), 3),
		"sellable_qty": round(sellable, 3),
		"reserved_qty": round(reserved, 3),
		"open_order_qty": round(ordered, 3),
		"committed_qty": round(committed, 3),
		"available_qty": round(sellable - reserved, 3),
		"net_available_qty": round(sellable - committed, 3),
	}
