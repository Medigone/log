# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

"""Réservation de stock interne à Distribution.

Chaque ligne de commande porte `custom_qte_reservee` (unité de stock). Une réservation reste
ouverte tant que la marchandise n'a pas quitté le dépôt : elle est consommée par les BL soumis et
par les BL brouillons déjà chargés dans un véhicule (`custom_stock_transferred`).

Disponible = stock vendable de l'entrepôt (`log.stock_sellable` : lots périmés exclus, 0 pour un
entrepôt non commercialisable) − réservations ouvertes des autres commandes.

Une réservation déjà posée par une commande sur un article et un entrepôt reste acquise : la
modifier sans l'augmenter, ou la réduire, ne demande jamais de stock. Seules une réservation
nouvelle (nouvelle ligne, autre article, autre entrepôt) et la part d'une augmentation sont
contrôlées contre le disponible. Aucune réservation existante n'est annulée automatiquement.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt

from log.stock_sellable import sellable_from_actual, sellable_stock

RESERVED_FIELD = "custom_qte_reservee"
CLOSED_ORDER_STATUSES = ("Closed", "Completed", "On Hold", "Cancelled")


def _has_reservation_field() -> bool:
	return bool(frappe.db.has_column("Sales Order Item", RESERVED_FIELD))


# Lecture verrouillante (partagée) : voit la dernière version validée, même en REPEATABLE READ.
CURRENT_READ = " lock in share mode"


def consumed_qty_by_so_item(so_items, current=False) -> dict[str, float]:
	"""Quantité (unité de stock) sortie du dépôt pour chaque ligne de commande.

	`current` : lecture verrouillante (dernière version validée), utilisée sous le verrou de réservation.
	"""
	names = sorted({name for name in so_items if name})
	if not names:
		return {}
	transferred = (
		"or (dn.docstatus = 0 and ifnull(dn.custom_stock_transferred, 0) = 1)"
		if frappe.db.has_column("Delivery Note", "custom_stock_transferred")
		else ""
	)
	rows = frappe.db.sql(
		f"""
		select dni.so_detail, sum(dni.stock_qty) as qty
		from `tabDelivery Note Item` dni
		inner join `tabDelivery Note` dn on dn.name = dni.parent
		where dni.so_detail in %(names)s
			and ifnull(dn.is_return, 0) = 0
			and (dn.docstatus = 1 {transferred})
		group by dni.so_detail{CURRENT_READ if current else ""}
		""",
		{"names": names},
		as_dict=True,
	)
	return {row.so_detail: flt(row.qty) for row in rows}


def _reservation_rows(item_codes, warehouse=None, exclude_order=None, current=False):
	codes = sorted({code for code in item_codes if code})
	if not codes or not _has_reservation_field():
		return []
	conditions = [
		"soi.item_code in %(codes)s",
		f"ifnull(soi.`{RESERVED_FIELD}`, 0) > 0",
		"so.docstatus < 2",
		"so.status not in %(closed)s",
	]
	values = {"codes": codes, "closed": CLOSED_ORDER_STATUSES}
	if warehouse:
		conditions.append("ifnull(nullif(soi.warehouse, ''), so.set_warehouse) = %(warehouse)s")
		values["warehouse"] = warehouse
	if exclude_order:
		conditions.append("so.name != %(exclude)s")
		values["exclude"] = exclude_order
	return frappe.db.sql(
		f"""
		select soi.name, soi.parent, soi.item_code, soi.`{RESERVED_FIELD}` as reserved
		from `tabSales Order Item` soi
		inner join `tabSales Order` so on so.name = soi.parent
		where {" and ".join(conditions)}{CURRENT_READ if current else ""}
		""",
		values,
		as_dict=True,
	)


def open_reservations(item_codes, warehouse=None, exclude_order=None, current=False) -> dict[str, float]:
	"""Réservations encore ouvertes par article (hors commande `exclude_order`).

	`current` : lectures verrouillantes, pour un calcul sous le verrou de réservation (`_lock_stock`).
	"""
	rows = _reservation_rows(item_codes, warehouse, exclude_order, current)
	consumed = consumed_qty_by_so_item((row.name for row in rows), current)
	totals: dict[str, float] = defaultdict(float)
	for row in rows:
		totals[row.item_code] += max(0.0, flt(row.reserved) - consumed.get(row.name, 0.0))
	return dict(totals)


def _open_ordered(item_codes, warehouse=None) -> dict[tuple[str, str], float]:
	"""Quantité commandée non encore sortie du dépôt (unité de stock), par (article, entrepôt).

	Mêmes commandes que les réservations : brouillons et validées, hors commandes clôturées/annulées.
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return {}
	conditions = ["soi.item_code in %(codes)s", "so.docstatus < 2", "so.status not in %(closed)s"]
	values = {"codes": codes, "closed": CLOSED_ORDER_STATUSES}
	if warehouse:
		conditions.append("ifnull(nullif(soi.warehouse, ''), so.set_warehouse) = %(warehouse)s")
		values["warehouse"] = warehouse
	rows = frappe.db.sql(
		f"""
		select soi.name, soi.item_code, ifnull(nullif(soi.warehouse, ''), so.set_warehouse) as warehouse,
			if(ifnull(soi.stock_qty, 0) > 0, soi.stock_qty, soi.qty * ifnull(nullif(soi.conversion_factor, 0), 1)) as qty
		from `tabSales Order Item` soi
		inner join `tabSales Order` so on so.name = soi.parent
		where {" and ".join(conditions)}
		""",
		values,
		as_dict=True,
	)
	consumed = consumed_qty_by_so_item(row.name for row in rows)
	totals: dict[tuple[str, str], float] = defaultdict(float)
	for row in rows:
		totals[(row.item_code, row.warehouse or "")] += max(0.0, flt(row.qty) - consumed.get(row.name, 0.0))
	return {key: qty for key, qty in totals.items() if qty}


def open_ordered_by_warehouse(item_code) -> dict[str, float]:
	"""Quantité en commande d'un article, par entrepôt."""
	return {warehouse: qty for (_code, warehouse), qty in _open_ordered([item_code]).items()}


def stock_overview(item_codes, warehouse) -> dict[str, dict]:
	"""Stock, vendable, réservé, en commande et disponible net (vendable − commandé) pour un entrepôt."""
	codes = sorted({code for code in item_codes if code})
	if not codes or not warehouse:
		return {}
	actual = actual_stock(codes, warehouse)
	sellable = sellable_stock(codes, warehouse)
	reserved = open_reservations(codes, warehouse)
	ordered = {code: qty for (code, _wh), qty in _open_ordered(codes, warehouse).items()}
	result = {}
	for code in codes:
		on_order = ordered.get(code, 0.0)
		booked = reserved.get(code, 0.0)
		result[code] = {
			"actual_qty": actual.get(code, 0.0),
			"sellable_qty": sellable.get(code, 0.0),
			"reserved_qty": booked,
			"ordered_qty": on_order,
			# Les réservations sont une partie du commandé : on ne les retranche pas deux fois.
			"net_qty": sellable.get(code, 0.0) - max(on_order, booked),
		}
	return result


def actual_stock(item_codes, warehouse) -> dict[str, float]:
	codes = sorted({code for code in item_codes if code})
	if not codes or not warehouse:
		return {}
	rows = frappe.get_all(
		"Bin",
		filters={"item_code": ["in", codes], "warehouse": warehouse},
		fields=["item_code", "actual_qty"],
	)
	return {row.item_code: flt(row.actual_qty) for row in rows}


def available_stock(item_codes, warehouse, exclude_order=None, locked_actual=None) -> dict[str, float]:
	"""Stock vendable − réservations ouvertes des autres commandes, par article.

	`locked_actual` : stock réel lu sous verrou (`_lock_stock`). Le calcul utilise alors des lectures
	verrouillantes, qui voient la dernière version validée : en REPEATABLE READ (isolation par défaut de
	MariaDB, non modifiée par Frappe), une lecture ordinaire renverrait l'instantané pris au début de la
	transaction, sans les réservations validées entre-temps par une autre commande.
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes or not warehouse:
		return {}
	if locked_actual is None:
		sellable = sellable_stock(codes, warehouse)
		reserved = open_reservations(codes, warehouse, exclude_order)
	else:
		sellable = sellable_from_actual(codes, warehouse, locked_actual)
		reserved = open_reservations(codes, warehouse, exclude_order, current=True)
	return {code: sellable.get(code, 0.0) - reserved.get(code, 0.0) for code in codes}


def order_open_reservations(order, warehouse, item_codes) -> dict[str, float]:
	"""Réservation encore ouverte d'une commande enregistrée, par article, pour cet entrepôt.

	Lu en base (dernière version validée, lecture verrouillante) : c'est la part déjà acquise.
	Un autre article ou un autre entrepôt n'a rien d'acquis : c'est un nouvel engagement.
	"""
	codes = sorted({code for code in item_codes if code})
	if not order or not warehouse or not codes or not _has_reservation_field():
		return {}
	rows = frappe.db.sql(
		f"""
		select soi.name, soi.item_code, soi.`{RESERVED_FIELD}` as reserved
		from `tabSales Order Item` soi
		inner join `tabSales Order` so on so.name = soi.parent
		where so.name = %(order)s and so.docstatus < 2 and soi.item_code in %(codes)s
			and ifnull(soi.`{RESERVED_FIELD}`, 0) > 0
			and ifnull(nullif(soi.warehouse, ''), so.set_warehouse) = %(warehouse)s{CURRENT_READ}
		""",
		{"order": order, "codes": codes, "warehouse": warehouse},
		as_dict=True,
	)
	consumed = consumed_qty_by_so_item((row.name for row in rows), current=True)
	totals: dict[str, float] = defaultdict(float)
	for row in rows:
		totals[row.item_code] += max(0.0, flt(row.reserved) - consumed.get(row.name, 0.0))
	return dict(totals)


def _lock_stock(item_codes, warehouse) -> dict[str, float] | None:
	"""Verrouille les lignes Bin des articles (ordre stable) jusqu'à la fin de la transaction et renvoie
	leur stock réel, lu par cette même lecture verrouillante (dernière version validée).

	Deux réservations simultanées sur les mêmes articles et le même entrepôt sont ainsi traitées
	l'une après l'autre : la seconde attend la validation (ou l'annulation) de la première, puis relit
	stock et réservations à jour. Un article sans Bin n'a pas de ligne à verrouiller : son stock est
	nul, rien ne peut y être réservé. Renvoie None hors base (tests unitaires).
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes or not warehouse or getattr(frappe.local, "db", None) is None:
		return None
	rows = frappe.db.sql(
		"""
		select item_code, actual_qty from `tabBin`
		where warehouse = %(warehouse)s and item_code in %(codes)s
		order by item_code
		for update
		""",
		{"warehouse": warehouse, "codes": codes},
	)
	return {code: flt(qty) for code, qty in rows or []}


def allocate_reservations(lines, warehouse, exclude_order=None, consumed=None, previous=None) -> list[float]:
	"""Réservation à poser sur chaque ligne (unité de stock).

	`lines` : dicts avec `item_code`, `qty` (unité de stock), `reserved_qty` (None = automatique) et
	optionnellement `so_detail` (ligne existante, pour tenir compte de ce qui est déjà sorti).
	`reserved_qty` compte aussi la part déjà sortie du dépôt.

	`previous` : réservation ouverte déjà acquise par la commande, par article (par défaut relue en
	base pour `exclude_order`). Elle est conservée sans contrôle, dans la limite de la quantité ;
	seul ce qui la dépasse est pris sur le disponible (vendable − réservations des autres commandes).
	Une réservation automatique prend donc toute la quantité restante dans la limite de l'acquis et
	du disponible, sans jamais réduire l'acquis ; une réservation saisie au-delà est refusée.
	"""
	consumed = consumed or {}
	codes = [line["item_code"] for line in lines]
	locked_actual = _lock_stock(codes, warehouse)
	if previous is None:
		previous = order_open_reservations(exclude_order, warehouse, codes) if exclude_order else {}
	available = available_stock(codes, warehouse, exclude_order, locked_actual=locked_actual)
	held = {code: max(flt(qty), 0.0) for code, qty in previous.items()}
	# Disponible au-delà de ce que la commande détient déjà (peut être négatif après péremption).
	free = {code: flt(available.get(code)) - held.get(code, 0.0) for code in set(available) | set(held)}
	result = []
	for line in lines:
		code = line["item_code"]
		already_out = consumed.get(line.get("so_detail"), 0.0)
		qty = max(0.0, flt(line["qty"]) - already_out)
		requested = line.get("reserved_qty")
		if requested is None:
			target = qty
		else:
			target = max(0.0, flt(requested) - already_out)
			if target > qty + 1e-9:
				frappe.throw(
					_("{0} : la réservation ({1}) dépasse la quantité commandée ({2}).").format(
						code, flt(requested), flt(line["qty"])
					)
				)
		keep = min(target, held.get(code, 0.0))
		held[code] = held.get(code, 0.0) - keep
		extra = target - keep
		room = max(0.0, free.get(code, 0.0))
		if requested is None:
			extra = min(extra, room)
		elif extra > room + 1e-9:
			frappe.throw(_("{0} : seulement {1} disponible(s) à réserver.").format(code, _qty(keep + room)))
		free[code] = free.get(code, 0.0) - extra
		# Valeur stockée = réservation ouverte + ce qui est déjà sorti (consommé) sur la ligne.
		result.append(flt(keep + extra + already_out, 6))
	return result


def _qty(value) -> str:
	value = flt(value, 3)
	return str(cint(value)) if value == cint(value) else str(value)


def open_commitment_lines(company, warehouses, item_codes) -> list[dict]:
	"""Engagements ouverts ligne par ligne, pour une société et ses entrepôts (lecture seule).

	Même périmètre que les réservations (`_reservation_rows`) et les commandes (`_open_ordered`) :
	commandes brouillon ou validées non clôturées, entrepôt de ligne ou de commande, diminuées de ce
	qui a quitté le dépôt (`consumed_qty_by_so_item`), en unité de stock. Contrairement aux fonctions
	transactionnelles, la société est filtrée explicitement et les lignes sans entrepôt ne sont prises
	que pour cette société. Chaque ligne renvoie :
	- `ordered` : reste à sortir ; `reserved` : réservation encore ouverte ;
	- `committed` = max(ordered, reserved) : engagement de la ligne (une réservation au-delà du
	  commandé, incohérente, n'est jamais perdue) ;
	- `delivery_date` : date de livraison de la ligne, sinon de la commande.
	"""
	codes = sorted({code for code in item_codes if code})
	if not codes:
		return []
	reserved_column = f"ifnull(soi.`{RESERVED_FIELD}`, 0)" if _has_reservation_field() else "0"
	rows = frappe.db.sql(
		f"""
		select soi.name, soi.parent, soi.item_code,
			ifnull(nullif(soi.warehouse, ''), so.set_warehouse) as warehouse,
			if(ifnull(soi.stock_qty, 0) > 0, soi.stock_qty, soi.qty * ifnull(nullif(soi.conversion_factor, 0), 1)) as qty,
			{reserved_column} as reserved,
			coalesce(soi.delivery_date, so.delivery_date) as delivery_date
		from `tabSales Order Item` soi
		inner join `tabSales Order` so on so.name = soi.parent
		where so.company = %(company)s and so.docstatus < 2 and so.status not in %(closed)s
			and soi.item_code in %(codes)s
		""",
		{"company": company, "codes": codes, "closed": CLOSED_ORDER_STATUSES},
		as_dict=True,
	)
	allowed = set(warehouses or [])
	rows = [row for row in rows if not row.warehouse or row.warehouse in allowed]
	return line_commitments(rows, consumed_qty_by_so_item(row.name for row in rows))


def line_commitments(rows, consumed) -> list[dict]:
	"""Calcul pur des engagements par ligne (voir `open_commitment_lines`)."""
	result = []
	for row in rows:
		out = flt(consumed.get(row["name"]))
		ordered = max(0.0, flt(row["qty"]) - out)
		reserved = max(0.0, flt(row["reserved"]) - out)
		committed = max(ordered, reserved)
		if committed <= 1e-9:
			continue
		result.append(
			{
				"name": row["name"],
				"order": row.get("parent"),
				"item_code": row["item_code"],
				"warehouse": row.get("warehouse"),
				"ordered": round(ordered, 6),
				"reserved": round(reserved, 6),
				"committed": round(committed, 6),
				"delivery_date": str(row["delivery_date"])[:10] if row.get("delivery_date") else None,
			}
		)
	return result
