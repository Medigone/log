"""Réservations concurrentes : test réel avec deux connexions MariaDB indépendantes.

À lancer UNIQUEMENT sur un site de développement ou de recette (`allow_tests` activé) :

    bench --site <site> execute log.tests.concurrency_reservations.run

Chaque scénario lance deux processus (deux connexions et deux transactions distinctes) qui passent par
la vraie saisie de commande (`order_entry_ops.save_order`). Le harnais pilote seulement le début et la fin
des transactions (commit ou rollback, comme le ferait la fin d'une requête HTTP). Les processus métier
ne font aucun commit intermédiaire. Les données sont préparées puis supprimées à la fin, y compris en
cas d'échec.
"""

from __future__ import annotations

import multiprocessing
import time
import traceback

import frappe
from frappe.utils import add_days, flt, nowdate

PREFIX = "CC-RECETTE"
RESULTS: list[bool] = []


# --- Processus concurrent ---------------------------------------------------------------------------


def _worker(site, sites_path, name, steps, events, queue):
	"""Exécute une suite d'étapes dans sa propre connexion (sa propre transaction)."""
	import frappe as fr

	fr.init(site=site, sites_path=sites_path)
	fr.connect()
	fr.set_user("Administrator")
	out = {"name": name, "orders": [], "errors": [], "waited": {}}
	try:
		for step in steps:
			kind = step[0]
			if kind == "wait":
				events[step[1]].wait(60)
			elif kind == "set":
				events[step[1]].set()
			elif kind == "read":
				# Lecture ordinaire : fixe l'instantané REPEATABLE READ de la transaction, comme le font
				# les lectures de save_order avant la réservation.
				fr.db.sql("select count(*) from `tabSales Order Item`")
			elif kind == "lock_wait_timeout":
				fr.db.sql(f"set session innodb_lock_wait_timeout = {int(step[1])}")
			elif kind == "order":
				from log.order_entry_ops import save_order

				started = time.monotonic()
				try:
					result = save_order(step[1])
					out["orders"].append(result["name"])
				except Exception as error:
					out["errors"].append(f"{type(error).__name__}: {error}")
					fr.db.rollback()
				out["waited"][step[2]] = round(time.monotonic() - started, 2)
			elif kind == "receipt":
				started = time.monotonic()
				try:
					CTX.update(company=step[5], wh=step[6])
					_stock_entry(step[1], step[2], step[3])
				except Exception as error:
					out["errors"].append(f"{type(error).__name__}: {error}")
					fr.db.rollback()
				out["waited"][step[4]] = round(time.monotonic() - started, 2)
			elif kind == "raw_lock":
				started = time.monotonic()
				try:
					fr.db.sql(
						"select name from `tabBin` where item_code = %s and warehouse = %s for update",
						(step[1], step[2]),
					)
				except Exception as error:
					out["errors"].append(f"{type(error).__name__}: {error}")
					fr.db.rollback()
				out["waited"][step[3]] = round(time.monotonic() - started, 2)
			elif kind == "sleep":
				time.sleep(step[1])
			elif kind == "commit":
				fr.db.commit()
			elif kind == "rollback":
				fr.db.rollback()
	except Exception:
		out["errors"].append(traceback.format_exc(limit=3))
		fr.db.rollback()
	finally:
		queue.put(out)
		fr.destroy()


def _run_parallel(*actors, release=None, release_after=None):
	"""Lance les acteurs (nom, étapes) en parallèle ; `release` est levé après `release_after`."""
	ctx = multiprocessing.get_context("spawn")
	names = {"a_locked", "b_started", "release", "a_done", "b_locked"}
	events = {name: ctx.Event() for name in names}
	queue = ctx.Queue()
	site, sites_path = frappe.local.site, frappe.local.sites_path
	processes = [
		ctx.Process(target=_worker, args=(site, sites_path, name, steps, events, queue))
		for name, steps in actors
	]
	for process in processes:
		process.start()
	if release:
		events[release_after].wait(60)
		time.sleep(release)
		events["release"].set()
	results = {}
	for _ in processes:
		out = queue.get(timeout=180)
		results[out["name"]] = out
	for process in processes:
		process.join(60)
	return results


# --- Données de test (validées, puis supprimées) ---------------------------------------------------


def _stock_entry(kind, item_code, qty, warehouse=None):
	doc = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": kind,
			"company": CTX["company"],
			"items": [
				{
					"item_code": item_code,
					"qty": qty,
					"basic_rate": 100,
					"t_warehouse": warehouse or CTX["wh"],
				}
			],
		}
	)
	doc.insert()
	doc.submit()
	return doc.name


CTX: dict = {}


def _setup():
	from log.receipt_ops import _receiving_warehouses

	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	CTX.update(company=company, wh=_receiving_warehouses(company)[0])
	customer = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": f"{PREFIX} Client",
			"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
			"territory": frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories",
		}
	)
	if customer.meta.has_field("custom_commune"):
		customer.custom_commune = frappe.get_all("Commune", limit=1, pluck="name")[0]
	customer.insert()
	CTX["customer"] = customer.name
	frappe.db.commit()


def _item(code, stock=None):
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": code,
			"item_group": frappe.db.get_value("Item Group", {"is_group": 1}, "name", order_by="lft asc"),
			"stock_uom": "Nos" if frappe.db.exists("UOM", "Nos") else frappe.db.get_value("UOM", {}, "name"),
			"is_stock_item": 1,
		}
	).insert()
	if stock:
		_stock_entry("Material Receipt", code, stock)
	frappe.db.commit()
	return code


def _payload(lines, name=None):
	return {
		"name": name,
		"customer": CTX["customer"],
		"warehouse": CTX["wh"],
		"delivery_date": add_days(nowdate(), 2),
		"lines": lines,
	}


def _reserved(item_code) -> float:
	from log.stock_reservation import RESERVED_FIELD

	frappe.db.rollback()  # relit les données validées par les autres connexions
	return flt(
		frappe.db.sql(
			f"""select sum(soi.`{RESERVED_FIELD}`) from `tabSales Order Item` soi
			join `tabSales Order` so on so.name = soi.parent
			where so.docstatus < 2 and soi.item_code = %s""",
			item_code,
		)[0][0]
	)


def _cleanup():
	"""Supprime toutes les données créées par ces scénarios (préfixe CC-RECETTE)."""
	frappe.db.rollback()
	items = frappe.get_all("Item", filters={"name": ["like", f"{PREFIX}%"]}, pluck="name")
	customers = frappe.get_all("Customer", filters={"customer_name": ["like", f"{PREFIX}%"]}, pluck="name")
	orders = frappe.get_all("Sales Order", filters={"customer": ["in", customers or [""]]}, pluck="name")
	entries = (
		frappe.get_all(
			"Stock Entry Detail", filters={"item_code": ["in", items]}, pluck="parent", distinct=True
		)
		if items
		else []
	)
	vouchers = list(dict.fromkeys(entries))
	for table, field, values in (
		("Sales Order Item", "parent", orders),
		("Sales Taxes and Charges", "parent", orders),
		("Payment Schedule", "parent", orders),
		("Sales Order", "name", orders),
		("Stock Ledger Entry", "voucher_no", vouchers),
		("GL Entry", "voucher_no", vouchers),
		("Repost Item Valuation", "voucher_no", vouchers),
		("Stock Entry Detail", "parent", vouchers),
		("Stock Entry", "name", vouchers),
		("Bin", "item_code", items),
		("Item Default", "parent", items),
		("Item", "name", items),
		("Dynamic Link", "link_name", customers),
		("Customer", "name", customers),
	):
		if values:
			frappe.db.sql(
				f"delete from `tab{table}` where `{field}` in %(values)s", {"values": tuple(values)}
			)
	frappe.db.commit()
	left = {
		"articles": frappe.db.count("Item", {"name": ["like", f"{PREFIX}%"]}),
		"clients": frappe.db.count("Customer", {"customer_name": ["like", f"{PREFIX}%"]}),
		"bins": frappe.db.count("Bin", {"item_code": ["like", f"{PREFIX}%"]}),
		"mouvements": frappe.db.count("Stock Ledger Entry", {"item_code": ["like", f"{PREFIX}%"]}),
	}
	print(f"Nettoyage : {left} (attendu : tout à 0)")
	return not any(left.values())


def check(label, got, expected):
	ok = got == expected
	RESULTS.append(ok)
	print(("OK     " if ok else "ÉCHEC  ") + f"{label} : obtenu {got!r}, attendu {expected!r}")


def check_true(label, condition, detail=""):
	RESULTS.append(bool(condition))
	print(("OK     " if condition else "ÉCHEC  ") + f"{label}{f' ({detail})' if detail else ''}")


# --- Scénarios ----------------------------------------------------------------------------------------

HOLD = 3  # secondes pendant lesquelles A garde son verrou avant de valider


def _a_holds(payload, end="commit"):
	return [("read",), ("order", payload, "a"), ("set", "a_locked"), ("wait", "release"), (end,)]


def _b_waits(payload):
	# B lit la base AVANT que A ne valide (instantané REPEATABLE READ ancien), puis réserve.
	return [("read",), ("wait", "a_locked"), ("set", "b_started"), ("order", payload, "b"), ("commit",)]


def scenario_main():
	print("\n— 1. Stock 100 : A réserve 80, B réserve 60 en même temps")
	item = _item(f"{PREFIX}-MAIN", 100)
	out = _run_parallel(
		("A", _a_holds(_payload([{"item_code": item, "qty": 80, "reserved_qty": 80}]))),
		("B", _b_waits(_payload([{"item_code": item, "qty": 60, "reserved_qty": 60}]))),
		release=HOLD,
		release_after="b_started",
	)
	check_true(
		"B a attendu le verrou de A", out["B"]["waited"].get("b", 0) >= HOLD - 0.5, f"{out['B']['waited']}"
	)
	check(
		"B refusée : seulement 20 disponibles",
		[e for e in out["B"]["errors"] if "seulement 20" in e] != [],
		True,
	)
	check("total réservé ≤ 100", _reserved(item), 80.0)

	print("\n— 1 bis. Même course, B en réservation automatique : plafonnée")
	item = _item(f"{PREFIX}-AUTO", 100)
	out = _run_parallel(
		("A", _a_holds(_payload([{"item_code": item, "qty": 80, "reserved_qty": 80}]))),
		("B", _b_waits(_payload([{"item_code": item, "qty": 60}]))),
		release=HOLD,
		release_after="b_started",
	)
	check("B plafonnée au disponible restant", _reserved(item), 100.0)
	check("aucune erreur", out["A"]["errors"] + out["B"]["errors"], [])


def scenario_rollback():
	print("\n— 2. A réserve 80 puis annule (rollback) : B obtient ses 60")
	item = _item(f"{PREFIX}-RB", 100)
	out = _run_parallel(
		("A", _a_holds(_payload([{"item_code": item, "qty": 80, "reserved_qty": 80}]), end="rollback")),
		("B", _b_waits(_payload([{"item_code": item, "qty": 60, "reserved_qty": 60}]))),
		release=HOLD,
		release_after="b_started",
	)
	check("B acceptée", out["B"]["errors"], [])
	check("réservé après rollback de A", _reserved(item), 60.0)


def scenario_timeout():
	print("\n— 3. Délai d'attente du verrou dépassé")
	item = _item(f"{PREFIX}-TO", 100)
	steps_b = [
		("lock_wait_timeout", 1),
		*_b_waits(_payload([{"item_code": item, "qty": 60, "reserved_qty": 60}])),
	]
	out = _run_parallel(
		("A", _a_holds(_payload([{"item_code": item, "qty": 80, "reserved_qty": 80}]))),
		("B", steps_b),
		release=HOLD,
		release_after="b_started",
	)
	check_true(
		"B échoue proprement (délai dépassé)",
		any("Timeout" in e for e in out["B"]["errors"]),
		str(out["B"]["errors"])[:160],
	)
	check("aucune réservation partielle de B", _reserved(item), 80.0)


def scenario_multi_items():
	print("\n— 4. Plusieurs articles, saisis dans des ordres différents (pas d'interblocage)")
	x, y = _item(f"{PREFIX}-MX", 100), _item(f"{PREFIX}-MY", 100)
	out = _run_parallel(
		(
			"A",
			_a_holds(
				_payload(
					[
						{"item_code": x, "qty": 80, "reserved_qty": 80},
						{"item_code": y, "qty": 80, "reserved_qty": 80},
					]
				)
			),
		),
		("B", _b_waits(_payload([{"item_code": y, "qty": 60}, {"item_code": x, "qty": 60}]))),
		release=HOLD,
		release_after="b_started",
	)
	check("aucun interblocage ni erreur", out["A"]["errors"] + out["B"]["errors"], [])
	check("réservé X et Y ≤ 100", (_reserved(x), _reserved(y)), (100.0, 100.0))


def scenario_no_bin():
	print("\n— 5. Article sans Bin (jamais stocké)")
	item = _item(f"{PREFIX}-NOBIN")
	out = _run_parallel(
		("A", _a_holds(_payload([{"item_code": item, "qty": 5}]))),
		("B", _b_waits(_payload([{"item_code": item, "qty": 5, "reserved_qty": 5}]))),
		release=1,
		release_after="b_started",
	)
	check(
		"A sans réservation, B refusée",
		(_reserved(item), any("seulement 0" in e for e in out["B"]["errors"])),
		(0.0, True),
	)


def scenario_concurrent_modification():
	print("\n— 6. Modification concurrente d'une réservation existante")
	item = _item(f"{PREFIX}-MOD", 100)
	from log.order_entry_ops import save_order

	existing = save_order(_payload([{"item_code": item, "qty": 90, "reserved_qty": 50}]))["name"]
	frappe.db.commit()
	out = _run_parallel(
		("A", _a_holds(_payload([{"item_code": item, "qty": 90, "reserved_qty": 90}], existing))),
		("B", _b_waits(_payload([{"item_code": item, "qty": 60, "reserved_qty": 60}]))),
		release=HOLD,
		release_after="b_started",
	)
	check("augmentation de A acceptée", out["A"]["errors"], [])
	check("B refusée : seulement 10", any("seulement 10" in e for e in out["B"]["errors"]), True)
	check("total réservé", _reserved(item), 90.0)


def scenario_concurrent_receipt():
	print("\n— 7. Réception concurrente pendant une réservation")
	item = _item(f"{PREFIX}-RCP", 100)
	out = _run_parallel(
		("A", _a_holds(_payload([{"item_code": item, "qty": 80, "reserved_qty": 80}]))),
		(
			"B",
			[
				("wait", "a_locked"),
				("set", "b_started"),
				("receipt", "Material Receipt", item, 50, "b", CTX["company"], CTX["wh"]),
				("commit",),
			],
		),
		release=HOLD,
		release_after="b_started",
	)
	check("réception aboutie", out["B"]["errors"], [])
	check_true(
		"la réception a attendu la fin de la réservation",
		out["B"]["waited"].get("b", 0) >= HOLD - 0.5,
		f"{out['B']['waited']}",
	)
	frappe.db.rollback()
	from log.stock_sellable import sellable_stock

	check(
		"stock vendable et réservé après coup",
		(sellable_stock([item], CTX["wh"])[item], _reserved(item)),
		(150.0, 80.0),
	)


def scenario_deadlock():
	print("\n— 8. Interblocage provoqué par un autre processus (ordre de verrouillage inverse)")
	x, y = _item(f"{PREFIX}-DX", 100), _item(f"{PREFIX}-DY", 100)
	# A (saisie de commande) verrouille X puis Y ; un processus externe tient Y puis demande X.
	out = _run_parallel(
		(
			"A",
			[
				("read",),
				("wait", "b_locked"),
				("order", _payload([{"item_code": x, "qty": 10}, {"item_code": y, "qty": 10}]), "a"),
				("commit",),
			],
		),
		(
			"B",
			[
				("raw_lock", y, CTX["wh"], "y"),
				("set", "b_locked"),
				("sleep", 1),
				("raw_lock", x, CTX["wh"], "x"),
				("sleep", 1),
				("rollback",),
			],
		),
	)
	errors = out["A"]["errors"] + out["B"]["errors"]
	check_true(
		"MariaDB détecte l'interblocage et annule une transaction",
		any("Deadlock" in e for e in errors),
		str(errors)[:200],
	)
	if any("Deadlock" in e for e in out["A"]["errors"]):
		check("la commande annulée ne laisse aucune réservation", (_reserved(x), _reserved(y)), (0.0, 0.0))
	else:
		check(
			"la commande aboutit après l'annulation de l'autre transaction",
			(_reserved(x), _reserved(y)),
			(10.0, 10.0),
		)


SCENARIOS = (
	scenario_main,
	scenario_rollback,
	scenario_timeout,
	scenario_multi_items,
	scenario_no_bin,
	scenario_concurrent_modification,
	scenario_concurrent_receipt,
	scenario_deadlock,
)


def run(only=None):
	if not frappe.conf.get("allow_tests"):
		frappe.throw("Test réservé aux sites de développement ou de recette : activez allow_tests.")
	RESULTS.clear()
	try:
		_cleanup()
		_setup()
		for scenario in SCENARIOS:
			if only and scenario.__name__ != f"scenario_{only}":
				continue
			try:
				scenario()
			except Exception:
				RESULTS.append(False)
				print("ÉCHEC  " + traceback.format_exc(limit=4))
	finally:
		clean = _cleanup()
	print(
		f"\n{RESULTS.count(True)} / {len(RESULTS)} contrôles réussis ; nettoyage {'complet' if clean else 'INCOMPLET'}."
	)
	if RESULTS.count(False) or not clean:
		frappe.throw(f"{RESULTS.count(False)} contrôle(s) en échec.")
