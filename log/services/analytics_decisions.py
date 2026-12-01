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


# --- Risque de péremption (FEFO) ---------------------------------------------------------------


def fefo_expiry_risk(
	batches, *, daily_qty, today, committed_qty=0.0, unit_cost=0.0, horizon_days=None
) -> dict:
	"""Quantité des lots (dépôts) qui ne sera probablement pas vendue avant sa DLC.

	Modèle FEFO : la demande (`daily_qty`, ventes nettes moyennes par jour) consomme les lots dans
	l'ordre des DLC. Les quantités déjà réservées (`committed_qty`) sortent d'abord, sur les lots les
	plus courts. Un lot n'est vendable que jusqu'à sa DLC ; ce qui reste à cette date est « à risque ».
	Les lots déjà périmés sont comptés à part (`expired_*`), jamais dans le risque futur. Les lots dont
	la DLC dépasse `horizon_days` ne sont pas évalués (`evaluated` = False) : ils restent dans l'ordre
	FEFO mais leur reste n'est pas compté comme à risque.
	"""
	today = getdate(today)
	rate = max(flt(daily_qty), 0.0)
	lots = sorted(
		(
			{**lot, "days": date_diff(getdate(lot["expiry_date"]), today)}
			for lot in batches
			if flt(lot.get("qty")) > 0
		),
		key=lambda lot: (lot["days"], lot.get("batch_no") or ""),
	)
	expired = [lot for lot in lots if lot["days"] < 0]
	alive = [{**lot, "remaining": flt(lot["qty"])} for lot in lots if lot["days"] >= 0]
	committed = max(flt(committed_qty), 0.0)
	for lot in alive:
		taken = min(committed, lot["remaining"])
		lot["remaining"] -= taken
		committed -= taken
	clock, detail = 0.0, []
	for lot in alive:
		window = max(lot["days"] - clock, 0.0)
		sold = min(lot["remaining"], rate * window)
		evaluated = horizon_days is None or lot["days"] <= horizon_days
		at_risk = lot["remaining"] - sold if evaluated else 0.0
		clock = clock + sold / rate if rate else clock
		if at_risk > 1e-9:
			clock = max(clock, float(lot["days"]))
		detail.append(
			{
				"batch_no": lot.get("batch_no"),
				"warehouse": lot.get("warehouse"),
				"qty": _round(lot["qty"], 3),
				"expiry_date": str(getdate(lot["expiry_date"])),
				"days": lot["days"],
				"sellable_qty": _round(flt(lot["qty"]) - at_risk, 3),
				"at_risk_qty": _round(at_risk, 3),
				"evaluated": evaluated,
			}
		)
	risky = [lot for lot in detail if flt(lot["at_risk_qty"]) > 0]
	expired_qty = sum(flt(lot["qty"]) for lot in expired)
	at_risk_qty = sum(flt(lot["at_risk_qty"]) for lot in risky)
	return {
		"expired_qty": _round(expired_qty, 3),
		"expired_value": _round(expired_qty * flt(unit_cost)),
		"at_risk_qty": _round(at_risk_qty, 3),
		"at_risk_value": _round(at_risk_qty * flt(unit_cost)),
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
					"evaluated": True,
					"expired": True,
				}
				for lot in expired
			),
			*({**lot, "expired": False} for lot in detail),
		],
	}


# --- Risque de rupture --------------------------------------------------------------------------


def incoming_within(purchase_orders, today, days) -> float:
	"""Reste à recevoir attendu d'ici `days` jours (sans date attendue : compté, faute de mieux)."""
	limit = getdate(today) + timedelta(days=max(int(days), 0))
	return sum(
		flt(po["qty"])
		for po in purchase_orders or []
		if not po.get("expected_date") or getdate(po["expected_date"]) <= limit
	)


def stockout_risk(
	*, net_available, daily_qty, daily_margin, lead_time_days, incoming_qty, low_cover_days
) -> dict | None:
	"""Rupture : stock disponible net (commandes en attente déduites) face à la demande moyenne.

	- couverture disponible = disponible net / demande journalière ;
	- couverture projetée = (disponible net + commandes fournisseurs attendues dans le délai) / demande ;
	- alerte si la couverture disponible est sous le seuil de couverture faible, ou si la couverture
	  projetée n'atteint pas le délai de réapprovisionnement ;
	- jours de rupture probables = horizon (max(délai, seuil)) - couverture projetée ;
	- marge menacée = jours de rupture x marge journalière moyenne (jamais une perte certaine).
	"""
	rate = flt(daily_qty)
	if rate <= 0:
		return None
	available = max(flt(net_available), 0.0)
	cover = available / rate
	projected = (available + max(flt(incoming_qty), 0.0)) / rate
	lead = max(int(lead_time_days or 0), 0)
	if cover >= low_cover_days and projected >= lead:
		return None
	horizon = max(lead, low_cover_days)
	shortage_days = max(horizon - projected, 0.0)
	return {
		"cover_days": _round(cover, 1),
		"projected_cover_days": _round(projected, 1),
		"shortage_days": _round(shortage_days, 1),
		"margin_at_risk": _round(max(flt(daily_margin), 0.0) * shortage_days),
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
		"reason": f"{TIER_LABELS[main['severity']]} : {REASONS[main['code']]}{when} · "
		f"{CONFIDENCE_LABELS[main['confidence']]}",
	}
