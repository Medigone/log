"""Contrôle d'intégration sur base réelle : stock vendable, réservations, Analyses et Pilotage.

À lancer UNIQUEMENT sur un site de recette ou de développement (`allow_tests` activé) :

    bench --site <recette> execute log.tests.integration_stock_sellable.run

Crée un article géré par lots (dont un lot qui se périme en stock), passe une commande par la vraie
saisie de commande, effectue des transferts et une livraison, vérifie les règles validées, puis annule
tout (rollback). Lève une erreur si un contrôle échoue. Rien n'est conservé en base.
"""

import frappe
from frappe.utils import add_days, nowdate

from log import stock_reservation as sr
from log import stock_sellable as ss

PREFIX = "SV-RECETTE"
results: list[bool] = []
ctx: dict = {}


def check(label, got, expected):
	ok = got == expected
	results.append(ok)
	print(("OK     " if ok else "ÉCHEC  ") + f"{label} : obtenu {got!r}, attendu {expected!r}")


def _refused(label, call, fragment):
	try:
		call()
	except frappe.ValidationError as error:
		check(label, fragment in str(error), True)
	else:
		check(label, "acceptée", "refusée")


def _item(code):
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": code,
			"item_group": frappe.db.get_value("Item Group", {"is_group": 1}, "name", order_by="lft asc"),
			"stock_uom": frappe.db.get_value("UOM", {}, "name", order_by="name asc")
			if not frappe.db.exists("UOM", "Nos")
			else "Nos",
			"is_stock_item": 1,
			"has_batch_no": 1,
			"has_expiry_date": 1,
			"shelf_life_in_days": 365,
		}
	).insert()
	return code


def _batch(name, code, expiry):
	frappe.get_doc({"doctype": "Batch", "batch_id": name, "item": code, "expiry_date": expiry}).insert()
	return name


def _stock_entry(kind, code, rows):
	doc = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": kind,
			"company": ctx["company"],
			"items": [
				{"item_code": code, "basic_rate": 100, "use_serial_batch_fields": 1, **row} for row in rows
			],
		}
	)
	doc.insert()
	doc.submit()


def _receive(code, rows, warehouse=None):
	_stock_entry(
		"Material Receipt",
		code,
		[{"qty": qty, "t_warehouse": warehouse or ctx["wh"], "batch_no": batch} for batch, qty in rows],
	)


def _transfer(code, batch, qty, source, target):
	_stock_entry(
		"Material Transfer",
		code,
		[{"qty": qty, "s_warehouse": source, "t_warehouse": target, "batch_no": batch}],
	)


def _customer():
	doc = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": f"{PREFIX} Client",
			"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
			"territory": frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories",
		}
	)
	if doc.meta.has_field("custom_commune"):
		doc.custom_commune = frappe.get_all("Commune", limit=1, pluck="name")[0]
	doc.insert()
	return doc.name


def _reserved(order):
	return [(row.item_code, row.get(sr.RESERVED_FIELD)) for row in frappe.get_doc("Sales Order", order).items]


def _payload(lines, name=None, warehouse=None, delivery_days=2):
	return {
		"name": name,
		"customer": ctx["customer"],
		"warehouse": warehouse or ctx["wh"],
		"delivery_date": add_days(nowdate(), delivery_days),
		"lines": lines,
	}


def _setup():
	from log.receipt_ops import _receiving_warehouses

	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	depots = _receiving_warehouses(company)
	transit = frappe.db.get_value(
		"Warehouse", {"company": company, "is_group": 0, "warehouse_type": "Transit", "disabled": 0}
	)
	if len(depots) < 2 or not transit:
		frappe.throw(
			"Il faut deux dépôts de vente et un entrepôt de transit dans la société pour ce contrôle."
		)
	ctx.update(company=company, wh=depots[0], wh2=depots[1], transit=transit)
	# Lots activés comme sur un site LOG (annulé à la fin).
	frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", 1)
	frappe.db.set_single_value("Stock Settings", "use_serial_batch_fields", 1)


def _scenario():
	from log import item_analytics_ops as ops
	from log import pilotage_ops
	from log.analytics_benchmark import _measure
	from log.order_entry_ops import save_order

	today, wh, co = nowdate(), ctx["wh"], ctx["company"]
	item = _item(f"{PREFIX}-A")
	old, new, last = f"{PREFIX}-OLD", f"{PREFIX}-NEW", f"{PREFIX}-TODAY"
	_receive(
		item,
		[
			(_batch(old, item, add_days(today, 30)), 10),
			(_batch(new, item, add_days(today, 200)), 5),
			(_batch(last, item, today), 2),
		],
	)
	# ERPNext refuse de recevoir un lot périmé : celui-ci se périme ensuite, en stock (cas réel).
	frappe.db.set_value("Batch", old, "expiry_date", add_days(today, -10))
	ctx["customer"] = _customer()

	print("— Stock vendable")
	check(
		"vendable (10 périmés ; 5 + 2 valables, dont un à DLC ce jour)",
		ss.sellable_stock([item], wh),
		{item: 7.0},
	)
	brk = ss.stock_breakdown(co, [item])[item]
	check(
		"physique / périmé / vendable",
		(brk["physical_qty"], brk["expired_qty"], brk["sellable_qty"]),
		(17.0, 10.0, 7.0),
	)
	check("disponible commercial = vendable", sr.available_stock([item], wh), {item: 7.0})

	print("— Création de commande")
	order = save_order(_payload([{"item_code": item, "qty": 9}]))["name"]
	check("réservation automatique plafonnée au vendable", _reserved(order), [(item, 7.0)])
	_refused(
		"nouvelle commande au-delà du disponible refusée",
		lambda: save_order(_payload([{"item_code": item, "qty": 3, "reserved_qty": 3}])),
		"seulement 0",
	)

	print("— Stock devenu non couvert (transfert vers le transit)")
	_transfer(item, new, 5, wh, ctx["transit"])
	check("vendable après départ vers le transit", ss.sellable_stock([item], wh), {item: 2.0})
	check(
		"rapport des réservations non couvertes",
		[
			(r["item_code"], r["deficit_qty"], [o["order"] for o in r["orders"]])
			for r in ss.uncovered_reservations(co)
		],
		[(item, 5.0, [order])],
	)

	print("— Modification administrative, réduction, augmentation, changement d'entrepôt")
	save_order(_payload([{"item_code": item, "qty": 9}], order, delivery_days=5))
	check(
		"date de livraison modifiée : réservation conservée malgré un vendable de 2",
		_reserved(order),
		[(item, 7.0)],
	)
	save_order(_payload([{"item_code": item, "qty": 9, "reserved_qty": 7}], order))
	check("réservation saisie inchangée acceptée", _reserved(order), [(item, 7.0)])
	save_order(_payload([{"item_code": item, "qty": 9, "reserved_qty": 4}], order))
	check("réduction acceptée", _reserved(order), [(item, 4.0)])
	_refused(
		"augmentation au-delà du vendable refusée",
		lambda: save_order(_payload([{"item_code": item, "qty": 9, "reserved_qty": 7}], order)),
		"seulement 4",
	)
	_refused(
		"changement d'entrepôt = nouvel engagement contrôlé",
		lambda: save_order(
			_payload([{"item_code": item, "qty": 9, "reserved_qty": 4}], order, warehouse=ctx["wh2"])
		),
		"seulement 0",
	)

	print("— Retour au dépôt et entrepôt non commercialisable")
	_transfer(item, new, 5, ctx["transit"], wh)
	check("vendable après retour au dépôt", ss.sellable_stock([item], wh), {item: 7.0})
	check("rapport vide après le retour", ss.uncovered_reservations(co), [])
	settings = frappe.get_single("Parametres Livraison")
	settings.append("entrepots_non_vendables", {"entrepot": wh, "motif": "Quarantaine"})
	settings.flags.ignore_validate = True
	settings.save()
	check("vendable d'un entrepôt en quarantaine", ss.sellable_stock([item], wh), {item: 0.0})
	settings.set("entrepots_non_vendables", [])
	settings.save()

	print("— Analyses et Pilotage (requêtes réelles)")
	delivery = frappe.get_doc(
		{
			"doctype": "Delivery Note",
			"customer": ctx["customer"],
			"company": co,
			"set_warehouse": wh,
			"items": [
				{
					"item_code": item,
					"qty": 2,
					"rate": 150,
					"warehouse": wh,
					"batch_no": new,
					"use_serial_batch_fields": 1,
				}
			],
		}
	)
	delivery.insert()
	delivery.submit()
	start = add_days(today, -89)
	row = next(r for r in ops.get_item_analytics(start, today)["items"] if r["item_code"] == item)
	check(
		"article : CA livré, coût historique, statut",
		(row["revenue"], row["cost"], row["cost_status"]),
		(300.0, 200.0, "historical"),
	)
	check("article : historique de stock exploitable", row["stock_history_available"], True)
	check(
		"article : lots périmés en capital menacé", any(a["code"] == "expired" for a in row["alerts"]), True
	)
	customer_row = ops.get_item_analytics(start, today, customer=ctx["customer"])["items"]
	check(
		"filtre client : GMROI masqué", [r["gmroi"] for r in customer_row if r["item_code"] == item], [None]
	)
	clients = ops.get_customer_analytics(start, today)["customers"]
	check(
		"clients : CA du client", [c["revenue"] for c in clients if c["customer"] == ctx["customer"]], [300.0]
	)
	batches = ops.get_item_analytics_detail(item, start, today)["batches"]
	check(
		"fiche article : lots de la société",
		sorted((b["batch_no"], b["qty"]) for b in batches),
		[(new, 3.0), (old, 10.0), (last, 2.0)],
	)
	stock_ops = pilotage_ops.get_stock_operations(start, today)
	check("Pilotage : lot périmé listé", item in [i["item_code"] for i in stock_ops["expiry"]["items"]], True)
	lot_value = next(i["value"] for i in stock_ops["expiry"]["items"] if i["item_code"] == item)
	# Fiche article sans valorisation : les lots sont valorisés au coût du stock de l'entrepôt.
	check("Pilotage : lots valorisés au coût de l'entrepôt (pas 0)", lot_value is not None and lot_value > 0, True)
	check(
		"Pilotage : rapport non couvert (structure)",
		sorted(pilotage_ops.get_uncovered_reservations()["totals"]),
		["deficit_qty", "lines", "orders"],
	)

	print("— Pas de requête par article")
	before = _measure(ops.get_item_analytics, {"from_date": start, "to_date": today})
	for n in range(10):
		code = _item(f"{PREFIX}-BULK-{n}")
		_receive(code, [(_batch(f"{PREFIX}-B{n}", code, add_days(today, 90)), 5)])
	after = _measure(ops.get_item_analytics, {"from_date": start, "to_date": today})
	check("nombre de requêtes identique avec 10 articles de plus", after["queries"], before["queries"])


def run():
	if not frappe.conf.get("allow_tests"):
		frappe.throw(
			"Contrôle réservé aux sites de recette : activez allow_tests (bench set-config allow_tests true)."
		)
	results.clear()
	ctx.clear()
	try:
		_setup()
		_scenario()
	finally:
		frappe.db.rollback()
	print(f"\n{results.count(True)} / {len(results)} contrôles réussis ; tout a été annulé (rollback).")
	if results.count(False):
		frappe.throw(f"{results.count(False)} contrôle(s) en échec.")
