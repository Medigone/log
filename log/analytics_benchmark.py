# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

"""Mesure des performances du module Analyses, à lancer sur un site de recette (lecture seule).

    bench --site <site> execute log.analytics_benchmark.run
    bench --site <site> execute log.analytics_benchmark.run --kwargs "{'periods': [30, 90], 'runs': 5}"

Pour chaque période (jours, se terminant aujourd'hui) et chaque endpoint : temps total, temps SQL
(somme des `frappe.db.sql`), temps Python (total - SQL), nombre de requêtes, taille de la réponse JSON
et les requêtes les plus lentes. Rien n'est écrit en base. Aucun cache n'est utilisé par le module :
chaque exécution est donc « à froid » côté application (le cache MariaDB reste actif).
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import timedelta

import frappe
from frappe.utils import getdate, nowdate

DEFAULT_PERIODS = (30, 90, 365, 730)


@contextmanager
def _sql_timer(stats: dict):
	original = frappe.db.sql

	def timed(query, *args, **kwargs):
		start = time.perf_counter()
		try:
			return original(query, *args, **kwargs)
		finally:
			elapsed = time.perf_counter() - start
			stats["sql"] += elapsed
			stats["queries"] += 1
			stats["slowest"].append((elapsed, " ".join(str(query).split())[:160]))

	frappe.db.sql = timed
	try:
		yield
	finally:
		frappe.db.sql = original


def _measure(method, kwargs) -> dict:
	stats = {"sql": 0.0, "queries": 0, "slowest": []}
	with _sql_timer(stats):
		start = time.perf_counter()
		result = method(**kwargs)
		total = time.perf_counter() - start
	size = len(frappe.as_json(result).encode())
	stats["slowest"].sort(reverse=True)
	return {
		"total_s": round(total, 3),
		"sql_s": round(stats["sql"], 3),
		"python_s": round(total - stats["sql"], 3),
		"queries": stats["queries"],
		"json_kb": round(size / 1024, 1),
		"json_bytes": size,
		"rows": len(result.get("items") or result.get("customers") or []),
		"slowest": [{"s": round(s, 3), "query": q} for s, q in stats["slowest"][:5]],
	}


def run(periods=DEFAULT_PERIODS, runs=3, user="Administrator") -> list[dict]:
	"""Exécute chaque endpoint `runs` fois par période ; garde le meilleur et le pire temps total."""
	from log import item_analytics_ops as ops

	frappe.set_user(user)
	today = getdate(nowdate())
	endpoints = {
		"articles": ops.get_item_analytics,
		"clients": ops.get_customer_analytics,
	}
	report = []
	for days in periods:
		from_date = str(today - timedelta(days=int(days) - 1))
		for name, method in endpoints.items():
			samples = [
				_measure(method, {"from_date": from_date, "to_date": str(today)}) for _ in range(int(runs))
			]
			best = min(samples, key=lambda sample: sample["total_s"])
			entry = {
				"period_days": int(days),
				"endpoint": name,
				**{key: value for key, value in best.items() if key != "slowest"},
				"worst_total_s": max(sample["total_s"] for sample in samples),
				"slowest_queries": best["slowest"],
			}
			report.append(entry)
			print(
				f"{days:>4} j  {name:<9} total {entry['total_s']:>7.3f} s (pire {entry['worst_total_s']:.3f})"
				f"  SQL {entry['sql_s']:>7.3f} s  Python {entry['python_s']:>7.3f} s"
				f"  {entry['queries']:>3} requêtes  {entry['json_kb']:>8.1f} Ko  {entry['rows']} lignes"
			)
	frappe.db.rollback()
	return report
