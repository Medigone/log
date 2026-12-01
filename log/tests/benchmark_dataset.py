"""Jeu de données synthétique pour mesurer les performances d'Analyses et de Pilotage.

À lancer UNIQUEMENT sur un site de développement ou de recette jetable (`allow_tests` activé) :

    bench --site <site> execute log.tests.benchmark_dataset.build --kwargs "{'items': 1500, 'customers': 400, 'days': 730, 'notes_per_day': 60}"
    bench --site <site> execute log.analytics_benchmark.run --kwargs "{'periods': [30, 90, 365, 730], 'runs': 3}"
    bench --site <site> execute log.tests.benchmark_dataset.clean

Les lignes sont insérées directement en SQL (pas de validation ERPNext) : le jeu sert uniquement à
mesurer des lectures. Toutes les lignes portent le préfixe `BM-` et sont supprimées par `clean`.
Ce ne sont PAS des données Modern Pharma : les volumes visent un ordre de grandeur plausible
(distributeur de 1 500 références, 400 pharmacies, 60 BL de 6 lignes par jour).
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

import frappe
from frappe.utils import getdate, nowdate

PREFIX = "BM-"
CHUNK = 2000


def _guard():
	if not frappe.conf.get("allow_tests"):
		frappe.throw("Réservé aux sites de recette : activez allow_tests.")


def _insert(table, columns, rows):
	if not rows:
		return
	cols = ", ".join(f"`{c}`" for c in columns)
	marks = "(" + ", ".join(["%s"] * len(columns)) + ")"
	for start in range(0, len(rows), CHUNK):
		chunk = rows[start : start + CHUNK]
		frappe.db.sql(
			f"insert into `tab{table}` ({cols}) values {', '.join([marks] * len(chunk))}",
			[value for row in chunk for value in row],
		)


def build(items=1500, customers=400, days=730, notes_per_day=60, lines_per_note=6, open_orders=300, seed=7):
	"""Crée le jeu de données (une transaction, validée à la fin). Durée : quelques minutes."""
	_guard()
	if frappe.db.exists("Item", f"{PREFIX}I-00000"):
		frappe.throw("Le jeu de données existe déjà : lancez clean d'abord.")
	from log.receipt_ops import _receiving_warehouses

	rnd = random.Random(seed)
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	warehouses = _receiving_warehouses(company)[:2]
	group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
	uom = "Nos" if frappe.db.exists("UOM", "Nos") else frappe.db.get_value("UOM", {}, "name")
	cgroup = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
	now = datetime.now()
	today = getdate(nowdate())
	common = lambda name: [name, now, now, "Administrator", "Administrator"]  # noqa: E731
	base = ["name", "creation", "modified", "owner", "modified_by"]

	codes = [f"{PREFIX}I-{n:05d}" for n in range(items)]
	rates = {code: round(rnd.uniform(50, 3000), 2) for code in codes}
	# ~ 20 % de références dormantes, ~ 10 % sans coût sur la fiche (valorisation par l'entrepôt).
	active = [code for code in codes if rnd.random() > 0.2]
	popularity = [rnd.paretovariate(1.2) for _ in active]
	_insert(
		"Item",
		[
			*base,
			"item_code",
			"item_name",
			"item_group",
			"stock_uom",
			"is_stock_item",
			"has_batch_no",
			"has_expiry_date",
			"valuation_rate",
			"docstatus",
			"disabled",
		],
		[
			[*common(c), c, f"Article {c}", group, uom, 1, 1, 1, 0 if rnd.random() < 0.1 else rates[c], 0, 0]
			for c in codes
		],
	)
	clients = [f"{PREFIX}C-{n:04d}" for n in range(customers)]
	_insert(
		"Customer",
		[*base, "customer_name", "customer_group", "customer_type", "docstatus", "disabled"],
		[[*common(c), f"Pharmacie {c}", cgroup, "Company", 0, 0] for c in clients],
	)

	# Trois lots par article : un périmé, un proche de la DLC, un lointain.
	batches = {}
	batch_rows = []
	for code in codes:
		for k, offset in enumerate((-rnd.randint(1, 60), rnd.randint(10, 150), rnd.randint(200, 700))):
			name = f"{PREFIX}B-{code[-5:]}-{k}"
			batches.setdefault(code, []).append(name)
			batch_rows.append([*common(name), name, code, today + timedelta(days=offset), 0, 0, 1])
	_insert(
		"Batch",
		[*base, "batch_id", "item", "expiry_date", "disabled", "docstatus", "use_batchwise_valuation"],
		batch_rows,
	)

	sle, bundles, entries, notes, lines = [], [], [], [], []
	balance = {}

	def move(code, warehouse, qty, posting, voucher_type, voucher_no, batch):
		key = (code, warehouse)
		balance[key] = balance.get(key, 0) + qty
		name = f"{PREFIX}SLE-{len(sle):07d}"
		bundle = f"{PREFIX}SBB-{len(sle):07d}"
		value = qty * rates[code]
		stamp = datetime.combine(posting, datetime.min.time()) + timedelta(hours=10)
		sle.append(
			[
				*common(name),
				code,
				warehouse,
				posting,
				stamp.time(),
				stamp,
				qty,
				value,
				0,
				company,
				voucher_type,
				voucher_no,
				balance[key],
				rates[code],
				bundle,
				1,
			]
		)
		bundles.append(
			[
				*common(bundle),
				code,
				warehouse,
				company,
				"Inward" if qty > 0 else "Outward",
				voucher_type,
				voucher_no,
				1,
				1,
			]
		)
		entries.append(
			[
				*common(f"{PREFIX}SBE-{len(sle):07d}"),
				bundle,
				"Serial and Batch Bundle",
				"entries",
				batch,
				warehouse,
				qty,
				value,
				1,
			]
		)

	start = today - timedelta(days=days - 1)
	# Stock initial puis réceptions hebdomadaires.
	for code in codes:
		move(
			code,
			warehouses[0],
			rnd.randint(50, 400),
			start - timedelta(days=1),
			"Stock Entry",
			f"{PREFIX}SE-0",
			batches[code][2],
		)
	for day in range(days):
		posting = start + timedelta(days=day)
		if day % 7 == 0:
			for code in rnd.sample(active, max(1, len(active) // 4)):
				move(
					code,
					warehouses[0],
					rnd.randint(20, 200),
					posting,
					"Purchase Receipt",
					f"{PREFIX}PR-{day}",
					batches[code][rnd.choice((1, 2))],
				)
		for n in range(notes_per_day):
			note = f"{PREFIX}DN-{day:04d}-{n:03d}"
			customer = rnd.choice(clients)
			notes.append(
				[*common(note), 1, company, customer, f"Pharmacie {customer}", posting, 0, "Completed"]
			)
			for idx, code in enumerate(set(rnd.choices(active, weights=popularity, k=lines_per_note)), 1):
				qty = rnd.randint(1, 12)
				price = round(rates[code] * 1.25, 2)
				net = round(price * qty * rnd.choice((1, 1, 1, 0.95, 0.9)), 2)
				lines.append(
					[
						*common(f"{note}-{idx}"),
						note,
						"Delivery Note",
						"items",
						idx,
						code,
						qty,
						qty,
						1,
						net,
						rates[code],
						price,
						warehouses[0],
						1,
					]
				)
				move(code, warehouses[0], -qty, posting, "Delivery Note", note, batches[code][1])

	_insert(
		"Delivery Note",
		[*base, "docstatus", "company", "customer", "customer_name", "posting_date", "is_return", "status"],
		notes,
	)
	_insert(
		"Delivery Note Item",
		[
			*base,
			"parent",
			"parenttype",
			"parentfield",
			"idx",
			"item_code",
			"qty",
			"stock_qty",
			"conversion_factor",
			"base_net_amount",
			"incoming_rate",
			"base_price_list_rate",
			"warehouse",
			"docstatus",
		],
		lines,
	)
	_insert(
		"Stock Ledger Entry",
		[
			*base,
			"item_code",
			"warehouse",
			"posting_date",
			"posting_time",
			"posting_datetime",
			"actual_qty",
			"stock_value_difference",
			"is_cancelled",
			"company",
			"voucher_type",
			"voucher_no",
			"qty_after_transaction",
			"valuation_rate",
			"serial_and_batch_bundle",
			"docstatus",
		],
		sle,
	)
	_insert(
		"Serial and Batch Bundle",
		[
			*base,
			"item_code",
			"warehouse",
			"company",
			"type_of_transaction",
			"voucher_type",
			"voucher_no",
			"has_batch_no",
			"docstatus",
		],
		bundles,
	)
	_insert(
		"Serial and Batch Entry",
		[
			*base,
			"parent",
			"parenttype",
			"parentfield",
			"batch_no",
			"warehouse",
			"qty",
			"stock_value_difference",
			"docstatus",
		],
		entries,
	)

	# Commandes ouvertes, dont une partie réservée.
	orders, order_lines, ordered = [], [], {}
	for n in range(open_orders):
		order = f"{PREFIX}SO-{n:04d}"
		due = today + timedelta(days=rnd.randint(0, 10))
		orders.append(
			[
				*common(order),
				1,
				company,
				rnd.choice(clients),
				today,
				due,
				"To Deliver and Bill",
				warehouses[0],
				0,
			]
		)
		for idx, code in enumerate(set(rnd.choices(active, weights=popularity, k=8)), 1):
			qty = rnd.randint(1, 10)
			reserved = qty if rnd.random() < 0.5 else 0
			ordered[code] = ordered.get(code, 0) + qty
			order_lines.append(
				[
					*common(f"{order}-{idx}"),
					order,
					"Sales Order",
					"items",
					idx,
					code,
					qty,
					qty,
					1,
					0,
					warehouses[0],
					due,
					reserved,
					1,
				]
			)
	_insert(
		"Sales Order",
		[
			*base,
			"docstatus",
			"company",
			"customer",
			"transaction_date",
			"delivery_date",
			"status",
			"set_warehouse",
			"per_delivered",
		],
		orders,
	)
	_insert(
		"Sales Order Item",
		[
			*base,
			"parent",
			"parenttype",
			"parentfield",
			"idx",
			"item_code",
			"qty",
			"stock_qty",
			"conversion_factor",
			"delivered_qty",
			"warehouse",
			"delivery_date",
			"custom_qte_reservee",
			"docstatus",
		],
		order_lines,
	)

	_insert(
		"Bin",
		[
			*base,
			"item_code",
			"warehouse",
			"actual_qty",
			"stock_value",
			"valuation_rate",
			"reserved_qty",
			"projected_qty",
			"stock_uom",
		],
		[
			[
				*common(f"{PREFIX}BIN-{i:06d}"),
				code,
				wh,
				qty,
				qty * rates[code],
				rates[code],
				ordered.get(code, 0),
				qty - ordered.get(code, 0),
				uom,
			]
			for i, ((code, wh), qty) in enumerate(balance.items())
		],
	)
	frappe.db.commit()
	print(
		f"Jeu créé : {items} articles, {customers} clients, {len(notes)} BL, {len(lines)} lignes de BL, "
		f"{len(sle)} écritures de stock, {len(order_lines)} lignes de commandes ouvertes."
	)


def clean():
	"""Supprime toutes les lignes `BM-` (et rien d'autre)."""
	_guard()
	like = f"{PREFIX}%"
	for table, field in (
		("Serial and Batch Entry", "name"),
		("Serial and Batch Bundle", "name"),
		("Stock Ledger Entry", "name"),
		("Delivery Note Item", "name"),
		("Delivery Note", "name"),
		("Sales Order Item", "name"),
		("Sales Order", "name"),
		("Bin", "name"),
		("Batch", "name"),
		("Customer", "name"),
		("Item", "name"),
	):
		frappe.db.sql(f"delete from `tab{table}` where `{field}` like %s", like)
	frappe.db.commit()
	frappe.clear_cache()
	print("Jeu de données BM- supprimé.")
