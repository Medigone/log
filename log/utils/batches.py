# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

"""Lots & dates de péremption : lecture partagée par la réception, la préparation et les BL."""

from __future__ import annotations

import frappe
from frappe.utils import cint, date_diff, flt, getdate, nowdate

SETTINGS_DOCTYPE = "Parametres Livraison"
THRESHOLD_FIELD = "seuil_dlc_proche_jours"
DEFAULT_THRESHOLD_DAYS = 30


def batch_expiry_map(batch_names) -> dict[str, str | None]:
	"""{lot: 'AAAA-MM-JJ' | None} ; aucune requête si aucun lot."""
	names = sorted({name for name in batch_names if name})
	if not names:
		return {}
	rows = frappe.get_all("Batch", filters={"name": ["in", names]}, fields=["name", "expiry_date"])
	return {row.name: str(row.expiry_date) if row.expiry_date else None for row in rows}


def stored_threshold():
	"""Valeur brute : get_single_value renvoie 0 pour un Int jamais enregistré, indiscernable d'un vrai 0."""
	rows = frappe.db.sql(
		"select value from `tabSingles` where doctype = %s and field = %s",
		(SETTINGS_DOCTYPE, THRESHOLD_FIELD),
	)
	return rows[0][0] if rows else None


def expiry_threshold_days() -> int:
	value = stored_threshold()
	if value in (None, ""):
		return DEFAULT_THRESHOLD_DAYS
	return max(cint(value), 0)


def is_expired(expiry_date, today=None) -> bool:
	"""Un lot reste valable le jour même de sa DLC (même règle qu'ERPNext)."""
	if not expiry_date:
		return False
	return getdate(expiry_date) < getdate(today or nowdate())


def is_expiry_soon(expiry_date, threshold_days: int, today=None) -> bool:
	if not expiry_date:
		return False
	return date_diff(getdate(expiry_date), getdate(today or nowdate())) <= threshold_days


def batch_display(batch_names) -> dict[str, dict]:
	"""{lot: {expiry_date, expiry_soon, expired}} pour l'affichage ; seuil lu une seule fois."""
	expiry = batch_expiry_map(batch_names)
	if not expiry:
		return {}
	threshold = expiry_threshold_days() if any(expiry.values()) else DEFAULT_THRESHOLD_DAYS
	return {
		name: {
			"expiry_date": date,
			"expiry_soon": is_expiry_soon(date, threshold),
			"expired": is_expired(date),
		}
		for name, date in expiry.items()
	}


# --- Soldes de lots par société et entrepôt (source unique : Analyses, Pilotage, stock vendable) ----


def batch_balances(company, item_codes) -> list[dict]:
	"""Quantité par (article, lot, entrepôt) de la société, lots avec DLC, à partir du Stock Ledger.

	Deux sources, comme `get_auto_batch_nos` d'ERPNext v16 : les bundles de lots (`Serial and Batch
	Entry`, quantités signées) et l'ancien champ `Stock Ledger Entry.batch_no`. Les mouvements signés
	des deux sources sont additionnés, puis seuls les soldes positifs sont gardés : un lot reçu par
	l'ancien mécanisme (+100) et sorti par bundle (-70) vaut 30. Une écriture portant un bundle n'est
	jamais relue par l'ancien champ (pas de double comptage, règle plus stricte qu'ERPNext).
	Les lots désactivés restent comptés : leur stock est physiquement présent.
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return []
	values = {"company": company, "items": tuple(codes)}
	bundled = frappe.db.sql(
		"""
		select sle.item_code, sbe.batch_no, sbe.warehouse, sum(sbe.qty) as qty, b.expiry_date,
			sum(sbe.stock_value_difference) as value, b.use_batchwise_valuation as batchwise
		from `tabStock Ledger Entry` sle
		join `tabSerial and Batch Entry` sbe on sbe.parent = sle.serial_and_batch_bundle
		join `tabBatch` b on b.name = sbe.batch_no
		where sle.is_cancelled = 0 and sle.company = %(company)s and sle.item_code in %(items)s
			and b.expiry_date is not null
		group by sle.item_code, sbe.batch_no, sbe.warehouse, b.expiry_date, b.use_batchwise_valuation
		""",
		values,
		as_dict=True,
	)
	legacy = frappe.db.sql(
		"""
		select sle.item_code, sle.batch_no, sle.warehouse, sum(sle.actual_qty) as qty, b.expiry_date,
			sum(sle.stock_value_difference) as value, b.use_batchwise_valuation as batchwise
		from `tabStock Ledger Entry` sle
		join `tabBatch` b on b.name = sle.batch_no
		where sle.is_cancelled = 0 and sle.company = %(company)s and sle.item_code in %(items)s
			and coalesce(sle.serial_and_batch_bundle, '') = '' and b.expiry_date is not null
		group by sle.item_code, sle.batch_no, sle.warehouse, b.expiry_date, b.use_batchwise_valuation
		""",
		values,
		as_dict=True,
	)
	return merge_batch_movements([*bundled, *legacy])


def merge_batch_movements(rows) -> list[dict]:
	"""Fusion des sommes signées par (article, lot, entrepôt) ; solde positif filtré après fusion."""
	merged: dict[tuple, dict] = {}
	for row in rows:
		key = (row["item_code"], row["batch_no"], row["warehouse"])
		entry = merged.setdefault(
			key,
			{
				"item_code": row["item_code"],
				"batch_no": row["batch_no"],
				"warehouse": row["warehouse"],
				"qty": 0.0,
				"value": 0.0,
				"batchwise": bool(cint(row.get("batchwise"))),
				"expiry_date": str(getdate(row["expiry_date"])),
			},
		)
		entry["qty"] += flt(row["qty"])
		# Valeur du lot : significative seulement en valorisation par lot (`use_batchwise_valuation`).
		entry["value"] += flt(row.get("value"))
	return [
		{**row, "qty": round(row["qty"], 6), "value": round(row["value"], 6)}
		for row in merged.values()
		if round(row["qty"], 6) > 0
	]


def items_with_expiring_batches(limit_date, item_codes=None) -> set[str]:
	"""Présélection : articles ayant un lot dont la DLC tombe avant `limit_date`.

	Ne dépend ni de `Batch.batch_qty` (global toutes sociétés, et parfois faux sur des données
	migrées) ni de `Batch.disabled` (un lot désactivé peut encore être en stock) : seule la DLC
	compte. Les quantités réelles sont ensuite recalculées par `batch_balances`.
	"""
	filters = {"expiry_date": ["<=", limit_date]}
	if item_codes is not None:
		codes = sorted({code for code in item_codes if code})
		if not codes:
			return set()
		filters["item"] = ["in", codes]
	return set(frappe.get_all("Batch", filters=filters, pluck="item", distinct=True))
