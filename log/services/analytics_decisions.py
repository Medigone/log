# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

"""Moteur décisionnel des Analyses : risques de stock, catégories d'impact et priorisation.

Calculs purs (aucun accès base). Les montants de catégories différentes ne s'additionnent jamais :
une perte constatée, un capital immobilisé et une marge future n'ont ni la même nature ni la même
certitude.
"""

from __future__ import annotations

from datetime import timedelta

from frappe.utils import date_diff, flt, getdate

# Catégories d'impact financier, dans l'ordre d'affichage.
IMPACT_CATEGORIES = (
	"realized_loss",  # Pertes réalisées : marge négative constatée sur la période
	"commercial_gap",  # Écarts commerciaux constatés : remises commerciales accordées
	"tied_capital",  # Capital immobilisé : stock dormant ou excédentaire
	"capital_at_risk",  # Capital menacé : lots périmés ou à risque de péremption
	"future_margin",  # Marge future potentiellement menacée : rupture, tarif sous le coût
)
ALERT_CATEGORY = {
	"negative_margin": "realized_loss",
	"discount": "commercial_gap",
	"dormant": "tied_capital",
	"overstock": "tied_capital",
	"expired": "capital_at_risk",
	"expiry": "capital_at_risk",
	"low_cover": "future_margin",
	"price_below_cost": "future_margin",
}
# Paliers de priorité : 0 urgent, 1 prioritaire, 2 à planifier.
TIERS = ("urgent", "priority", "planned")
CONFIDENCE_RANK = {"high": 0, "medium": 1, "low": 2}


def _round(value, precision=2):
	return None if value is None else round(flt(value), precision)


# --- Chronologie de la demande ----------------------------------------------------------------


def day_offset(value, today) -> int | None:
	"""Jours entre aujourd'hui et une date (négatif si passée), None sans date."""
	return date_diff(getdate(value), getdate(today)) if value else None


def due_day(delivery_date, today) -> int:
	"""Jour d'échéance d'un engagement : sa date de livraison, ou J+1 si passée ou absente (prudence)."""
	offset = day_offset(delivery_date, today)
	return 1 if offset is None or offset < 1 else offset


def demand_timeline(*, daily_qty, commitments, today, days) -> list[float]:
	"""Demande prévue pour les jours 1..`days` (index 0 = jour 1), sans double comptage.

	La prévision historique (ventes nettes moyennes par jour) inclut déjà les commandes à venir ; les
	engagements ouverts (commandes non sorties) sont dus à leur date de livraison. Demande cumulée au
	jour t = max(engagements dus jusqu'à t, prévision x t) : une commande n'est ajoutée à la prévision
	que pour la part qui la dépasse.
	"""
	days = max(int(days), 0)
	due = [0.0] * (days + 1)
	for line in commitments or []:
		day = due_day(line.get("delivery_date"), today)
		if day <= days:
			due[day] += max(flt(line.get("committed")), 0.0)
	rate = max(flt(daily_qty), 0.0)
	result, committed, previous = [], 0.0, 0.0
	for day in range(1, days + 1):
		committed += due[day]
		covered = max(committed, rate * day)
		result.append(covered - previous)
		previous = covered
	return result


# --- Risque de péremption (FEFO) ---------------------------------------------------------------


def fefo_expiry_risk(
	batches,
	*,
	daily_qty,
	today,
	commitments=(),
	assignments=None,
	unit_cost=0.0,
	horizon_days=None,
) -> dict:
	"""Quantité des lots (dépôts) qui ne sera probablement pas vendue avant sa DLC.

	Simulation jour par jour (jour 1 = demain) de la demande `demand_timeline` :
	- un engagement dont la ligne a un lot affecté (liste de préparation, `assignments`) sort ce lot
	  à sa date de livraison, s'il est encore valable ce jour-là ;
	- le reste de la demande consomme les lots valables dans l'ordre des DLC (FEFO) ;
	- un lot est vendable jusqu'à sa DLC incluse ; une réservation livrée après la DLC ne le sauve pas.
	Résultat par lot : périmé, quantité probablement écoulée, quantité à risque, ou non évalué (DLC
	au-delà de `horizon_days` : ni écoulable ni à risque, simplement non projeté).
	"""
	today = getdate(today)
	assignments = assignments or {}
	lots = sorted(
		(
			{**lot, "days": date_diff(getdate(lot["expiry_date"]), today), "remaining": flt(lot["qty"])}
			for lot in batches
			if flt(lot.get("qty")) > 0
		),
		key=lambda lot: (lot["days"], lot.get("batch_no") or "", lot.get("warehouse") or ""),
	)
	expired = [lot for lot in lots if lot["days"] < 0]
	alive = [lot for lot in lots if lot["days"] >= 0]
	evaluated = [lot for lot in alive if horizon_days is None or lot["days"] <= horizon_days]
	last_day = max((lot["days"] for lot in evaluated), default=0)
	demand = demand_timeline(daily_qty=daily_qty, commitments=commitments, today=today, days=last_day)
	assigned: dict[int, list[tuple]] = {}
	for line in commitments or []:
		budget = max(flt(line.get("committed")), 0.0)
		for item in assignments.get(line.get("name")) or []:
			qty = min(flt(item["qty"]), budget)
			budget -= qty
			if qty > 0:
				day = due_day(line.get("delivery_date"), today)
				assigned.setdefault(day, []).append((item["batch_no"], item.get("warehouse"), qty))
	for day in range(1, last_day + 1):
		need = demand[day - 1]
		for batch_no, warehouse, qty in assigned.get(day, []):
			for lot in alive:
				if lot.get("batch_no") == batch_no and (not warehouse or lot.get("warehouse") == warehouse):
					if lot["days"] >= day:
						taken = min(qty, lot["remaining"], need)
						lot["remaining"] -= taken
						need -= taken
						qty -= taken
		for lot in alive:
			if need <= 1e-9:
				break
			if lot["days"] >= day and lot["remaining"] > 0:
				taken = min(need, lot["remaining"])
				lot["remaining"] -= taken
				need -= taken
	detail = []
	for lot in alive:
		is_evaluated = horizon_days is None or lot["days"] <= horizon_days
		at_risk = lot["remaining"] if is_evaluated else None
		detail.append(
			{
				"batch_no": lot.get("batch_no"),
				"warehouse": lot.get("warehouse"),
				"qty": _round(lot["qty"], 3),
				"expiry_date": str(getdate(lot["expiry_date"])),
				"days": lot["days"],
				"sellable_qty": _round(flt(lot["qty"]) - lot["remaining"], 3) if is_evaluated else None,
				"at_risk_qty": _round(at_risk, 3) if is_evaluated else None,
				"not_evaluated_qty": None if is_evaluated else _round(lot["qty"], 3),
				"evaluated": is_evaluated,
				"expired": False,
			}
		)
	risky = [lot for lot in detail if lot["evaluated"] and flt(lot["at_risk_qty"]) > 1e-9]
	expired_qty = sum(flt(lot["qty"]) for lot in expired)
	at_risk_qty = sum(flt(lot["at_risk_qty"]) for lot in risky)
	return {
		"expired_qty": _round(expired_qty, 3),
		"expired_value": _round(expired_qty * flt(unit_cost)),
		"at_risk_qty": _round(at_risk_qty, 3),
		"at_risk_value": _round(at_risk_qty * flt(unit_cost)),
		"sellable_qty": _round(sum(flt(lot["sellable_qty"]) for lot in detail if lot["evaluated"]), 3),
		"not_evaluated_qty": _round(
			sum(flt(lot["not_evaluated_qty"]) for lot in detail if not lot["evaluated"]), 3
		),
		"risk_days": risky[0]["days"] if risky else None,
		"next_expiry": detail[0]["expiry_date"] if detail else None,
		"batches": [
			*(
				{
					"batch_no": lot.get("batch_no"),
					"warehouse": lot.get("warehouse"),
					"qty": _round(lot["qty"], 3),
					"expiry_date": str(getdate(lot["expiry_date"])),
					"days": lot["days"],
					"sellable_qty": 0.0,
					"at_risk_qty": _round(lot["qty"], 3),
					"not_evaluated_qty": None,
					"evaluated": True,
					"expired": True,
				}
				for lot in expired
			),
			*detail,
		],
	}


# --- Approvisionnements et risque de rupture --------------------------------------------------------

SUPPLY_KINDS = ("dated", "late", "undated", "beyond_horizon", "other_warehouse")


def classify_supply(purchase_orders, today, horizon_days) -> dict:
	"""Réceptions fournisseurs : datées dans l'horizon, en retard, sans date, hors horizon, ou vers un
	entrepôt qui n'est pas un dépôt de vente. Seules les réceptions datées et non échues sont sûres."""
	result = {kind: 0.0 for kind in SUPPLY_KINDS}
	dated: list[tuple[int, float]] = []
	for po in purchase_orders or []:
		qty = max(flt(po.get("qty")), 0.0)
		if po.get("sellable_warehouse") is False:
			result["other_warehouse"] += qty
			continue
		offset = day_offset(po.get("expected_date"), today)
		if offset is None:
			result["undated"] += qty
		elif offset < 0:
			result["late"] += qty
		elif offset > horizon_days:
			result["beyond_horizon"] += qty
		else:
			result["dated"] += qty
			dated.append((offset, qty))
	return {**{kind: _round(qty, 3) for kind, qty in result.items()}, "receipts": sorted(dated)}


def simulate_stockout(*, sellable, demand, receipts, today, unit_margin) -> dict:
	"""Simulation déterministe jour par jour (jour 1 = demain).

	Conventions :
	- une réception datée du jour d est disponible pour la demande du jour d + 1 (réception en cours
	  de journée) ; une réception d'aujourd'hui sert dès demain ;
	- la demande non servie est reportée (carnet) et servie en priorité à la réception suivante : ce
	  n'est pas une vente perdue d'office ; la marge correspondante est « menacée » (retard ou perte) ;
	- quantité non satisfaite = demande qui n'a pas pu être servie le jour prévu (chaque unité une fois).
	`demand` couvre les jours 1..N ; le jour N+1 éventuel sert uniquement à dater le retour à la normale.
	"""
	stock = max(flt(sellable), 0.0)
	arrivals: dict[int, float] = {}
	for offset, qty in receipts:
		arrivals[offset + 1] = arrivals.get(offset + 1, 0.0) + qty
	horizon = len(demand)
	backlog, unmet, shortage_days = 0.0, 0.0, 0
	first_shortage = recovery = None
	for day in range(1, horizon + 2):
		stock += arrivals.get(day, 0.0)
		need = demand[day - 1] if day <= horizon else 0.0
		free = max(stock - backlog, 0.0)
		served = min(stock, backlog + need)
		stock -= served
		backlog = backlog + need - served
		if day <= horizon:
			missed = max(need - free, 0.0)
			unmet += missed
			if missed > 1e-9 and first_shortage is None:
				first_shortage = day
			if backlog > 1e-9:
				shortage_days += 1
		if first_shortage is not None and recovery is None and backlog <= 1e-9 and day > first_shortage:
			recovery = day
	start = getdate(today)

	def date_of(day):
		return str(start + timedelta(days=day)) if day is not None else None

	return {
		"horizon_days": horizon,
		"first_shortage_in_days": first_shortage,
		"first_shortage_date": date_of(first_shortage),
		"depletion_date": date_of(first_shortage - 1) if first_shortage else None,
		"stockout_days": shortage_days,
		"unmet_qty": _round(unmet, 3),
		"recovery_date": date_of(recovery),
		# Marge unitaire inconnue (aucune vente sur la période) : non estimable, et non pas nulle.
		"margin_at_risk": None if unit_margin is None else _round(unmet * max(flt(unit_margin), 0.0)),
	}


def stockout_risk(
	*,
	sellable,
	daily_qty,
	commitments,
	purchase_orders,
	today,
	lead_time_days,
	low_cover_days,
	unit_margin,
) -> dict | None:
	"""Risque de rupture, scénario prudent et scénario optimiste.

	Horizon = max(délai de réapprovisionnement, seuil de couverture faible) : on ne peut pas recevoir
	avant le délai une commande passée aujourd'hui. Stock initial = stock vendable (hors véhicules et
	lots périmés) ; demande = `demand_timeline` (engagements à leur date de livraison, prévision
	historique, sans double comptage).
	- prudent : seules les réceptions datées et non échues, vers un dépôt de vente ;
	- optimiste : en plus, réceptions en retard et sans date supposées arriver aujourd'hui.
	"""
	horizon = max(int(lead_time_days or 0), int(low_cover_days or 0), 1)
	demand = demand_timeline(daily_qty=daily_qty, commitments=commitments, today=today, days=horizon)
	if sum(demand) <= 1e-9:
		return None
	supply = classify_supply(purchase_orders, today, horizon)
	prudent = simulate_stockout(
		sellable=sellable, demand=demand, receipts=supply["receipts"], today=today, unit_margin=unit_margin
	)
	uncertain = flt(supply["late"]) + flt(supply["undated"])
	optimistic = (
		simulate_stockout(
			sellable=sellable,
			demand=demand,
			receipts=[*supply["receipts"], (0, uncertain)],
			today=today,
			unit_margin=unit_margin,
		)
		if uncertain > 0
		else prudent
	)
	return {
		"prudent": prudent,
		"optimistic": optimistic,
		"supply": {kind: supply[kind] for kind in SUPPLY_KINDS},
		"demand_qty": _round(sum(demand), 3),
		"committed_qty": _round(
			sum(
				flt(line.get("committed"))
				for line in commitments or []
				if due_day(line.get("delivery_date"), today) <= horizon
			),
			3,
		),
		"assumptions": [
			f"Horizon de {horizon} j (délai de réapprovisionnement ou seuil de couverture faible)",
			f"Demande : {_round(flt(daily_qty), 2)} par jour (ventes nettes moyennes) ou commandes ouvertes si plus élevées",
			"Commandes sans date ou en retard de livraison : dues dès demain",
			"Demande non servie reportée au prochain arrivage (carnet), pas une vente perdue d'office",
			"Scénario prudent : réceptions datées et non échues vers un dépôt de vente uniquement",
		],
	}


# --- Alertes, catégories et priorités -------------------------------------------------------------


def margin_confidence(cost_status) -> str:
	return {"historical": "high", "high": "high", "moderate": "medium"}.get(cost_status, "low")


def tier_for(code, horizon_days, *, urgent_days, priority_days) -> str:
	"""Palier explicable : urgent si le risque se matérialise sous `urgent_days`, prioritaire sous
	`priority_days` ou si une perte est constatée, à planifier sinon (capital immobilisé, écarts)."""
	if code == "expired":
		return "urgent"
	if code in ("expiry", "low_cover"):
		if horizon_days is not None and horizon_days <= urgent_days:
			return "urgent"
		if horizon_days is not None and horizon_days <= priority_days:
			return "priority"
		return "planned"
	if code in ("negative_margin", "price_below_cost"):
		return "priority"
	return "planned"


def make_alert(
	code,
	*,
	tone,
	amount,
	value=None,
	basis="observed",
	confidence="high",
	calculation="",
	horizon_days=None,
	time_horizon=None,
	urgent_days=7,
	priority_days=30,
) -> dict:
	"""Alerte normalisée. `basis` : `observed` (constaté), `estimated` (coûts estimés), `projected`
	(projection) ; `horizon_days` : délai avant matérialisation (None = déjà constaté / actuel)."""
	category = ALERT_CATEGORY.get(code)
	amount = _round(max(flt(amount), 0.0))
	return {
		"code": code,
		"tone": tone,
		"impact": amount,
		"impact_amount": amount,
		"impact_category": category,
		"value": value,
		"estimated": basis != "observed",
		"basis": basis,
		"confidence": confidence,
		"calculation_basis": calculation,
		"time_horizon": time_horizon
		or (
			"past" if code in ("negative_margin", "discount") else "now" if horizon_days is None else "future"
		),
		"horizon_days": horizon_days,
		"severity": tier_for(code, horizon_days, urgent_days=urgent_days, priority_days=priority_days)
		if category
		else None,
	}


def priority_key(alert) -> tuple:
	"""Ordre explicable : palier, puis données fiables avant peu fiables, puis montant décroissant."""
	return (
		TIERS.index(alert["severity"]),
		alert["confidence"] == "low",
		-flt(alert["impact_amount"]),
	)


def item_impacts(alerts) -> dict:
	"""Montant par catégorie pour un article (les alertes d'une catégorie sont déjà exclusives)."""
	result = dict.fromkeys(IMPACT_CATEGORIES, 0.0)
	for alert in alerts:
		if alert.get("impact_category"):
			result[alert["impact_category"]] += flt(alert["impact_amount"])
	return {key: _round(value) for key, value in result.items()}


TIER_LABELS = {"urgent": "Urgent", "priority": "Prioritaire", "planned": "À planifier"}
REASONS = {
	"negative_margin": "perte constatée sur la période",
	"discount": "remises commerciales accordées",
	"dormant": "capital immobilisé sans vente",
	"overstock": "stock au-delà de la couverture cible",
	"expired": "lots périmés en stock",
	"expiry": "lots qui ne seront probablement pas vendus avant leur DLC",
	"low_cover": "rupture probable avant réapprovisionnement",
	"price_below_cost": "tarif actuel sous le coût",
}
CONFIDENCE_LABELS = {"high": "données fiables", "medium": "estimation", "low": "données peu fiables"}
CATEGORY_LABELS = {
	"realized_loss": "perte réalisée",
	"commercial_gap": "écart commercial",
	"tied_capital": "capital immobilisé",
	"capital_at_risk": "capital menacé",
	"future_margin": "marge future menacée",
}


def priority_of(alerts) -> dict | None:
	"""Alerte qui fixe la priorité de l'article, avec sa justification en clair."""
	ranked = sorted((alert for alert in alerts if alert.get("severity")), key=priority_key)
	if not ranked:
		return None
	main = ranked[0]
	when = ""
	if main["horizon_days"] is not None and main["code"] != "expired":
		when = f" d'ici {main['horizon_days']} j" if main["horizon_days"] > 0 else " dès aujourd'hui"
	return {
		"tier": main["severity"],
		"rank": list(priority_key(main)),
		"code": main["code"],
		"amount": main["impact_amount"],
		"category": main["impact_category"],
		"horizon_days": main["horizon_days"],
		"confidence": main["confidence"],
		"reason": f"{TIER_LABELS[main['severity']]} : {REASONS[main['code']]}{when} · "
		f"{CATEGORY_LABELS[main['impact_category']]} · {CONFIDENCE_LABELS[main['confidence']]}",
	}
