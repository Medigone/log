# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

"""Paramètres du module Analyses (Single `Parametres Analyses`), avec valeurs par défaut.

Le seuil de péremption reste dans `Parametres Livraison` (source unique, cf. `log.utils.batches`).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, flt

DOCTYPE = "Parametres Analyses"

# Champ -> (valeur par défaut, type, minimum, maximum). Les taux sont saisis en % (Percent Frappe).
FIELDS: dict[str, tuple[float, str, float, float]] = {
	"seuil_stock_dormant_jours": (90, "int", 1, 3650),
	"seuil_couverture_faible_jours": (7, "int", 1, 365),
	"seuil_surstock_jours": (120, "int", 1, 3650),
	"delai_reappro_defaut_jours": (7, "int", 0, 365),
	"seuil_remise_commerciale": (10, "percent", 0, 100),
	"seuil_fiabilite_elevee": (5, "percent", 0, 100),
	"seuil_fiabilite_insuffisante": (20, "percent", 0, 100),
	"horizon_urgent_jours": (7, "int", 1, 365),
	"horizon_prioritaire_jours": (30, "int", 1, 3650),
}


LABELS = {
	"seuil_stock_dormant_jours": "Stock dormant après (jours sans vente)",
	"seuil_couverture_faible_jours": "Couverture faible sous (jours)",
	"seuil_surstock_jours": "Surstock au-delà de (jours de couverture)",
	"delai_reappro_defaut_jours": "Délai de réapprovisionnement par défaut (jours)",
	"seuil_remise_commerciale": "Remise commerciale importante à partir de (%)",
	"seuil_fiabilite_elevee": "Fiabilité élevée sous (%)",
	"seuil_fiabilite_insuffisante": "Fiabilité insuffisante à partir de (%)",
	"horizon_urgent_jours": "Urgent : risque attendu sous (jours)",
	"horizon_prioritaire_jours": "Prioritaire : risque attendu sous (jours)",
}


def resolve(stored: dict | None, clamp: bool = True) -> dict:
	"""Valeurs effectives : la valeur enregistrée si elle existe, sinon le défaut (bornée si `clamp`)."""
	stored = stored or {}
	result = {}
	for field, (default, kind, low, high) in FIELDS.items():
		raw = stored.get(field)
		value = default if raw in (None, "") else (cint(raw) if kind == "int" else flt(raw))
		result[field] = min(max(value, low), high) if clamp else value
	return result


def validate(values: dict) -> None:
	"""Cohérence entre seuils ; lève une erreur lisible en français."""
	for field, (_default, kind, low, high) in FIELDS.items():
		value = values.get(field)
		if value in (None, ""):
			continue
		number = cint(value) if kind == "int" else flt(value)
		if number < low or number > high:
			frappe.throw(
				_("Valeur hors limites pour « {0} » : entre {1} et {2}.").format(LABELS[field], low, high)
			)
	if flt(values.get("seuil_fiabilite_elevee")) >= flt(values.get("seuil_fiabilite_insuffisante")):
		frappe.throw(
			_("Le seuil de fiabilité élevée doit être inférieur au seuil de fiabilité insuffisante.")
		)
	if cint(values.get("seuil_couverture_faible_jours")) >= cint(values.get("seuil_surstock_jours")):
		frappe.throw(_("Le seuil de couverture faible doit être inférieur au seuil de surstock."))
	if cint(values.get("horizon_urgent_jours")) > cint(values.get("horizon_prioritaire_jours")):
		frappe.throw(_("L'horizon urgent ne peut pas dépasser l'horizon prioritaire."))


def get_settings() -> dict:
	"""Paramètres effectifs ; valeurs par défaut si le DocType n'est pas encore migré."""
	if not frappe.db.exists("DocType", DOCTYPE):
		return resolve({})
	# `get_singles_dict` ne renvoie que les valeurs enregistrées : un Int jamais saisi reste au défaut.
	return resolve(frappe.db.get_singles_dict(DOCTYPE))


def engine_thresholds(settings: dict) -> dict:
	"""Paramètres convertis pour le moteur de calcul (`log.services.item_analytics`)."""
	return {
		"dormant_days": settings["seuil_stock_dormant_jours"],
		"low_cover_days": settings["seuil_couverture_faible_jours"],
		"overstock_days": settings["seuil_surstock_jours"],
		"default_lead_time_days": settings["delai_reappro_defaut_jours"],
		"discount_rate": settings["seuil_remise_commerciale"] / 100,
		"cost_high_share": settings["seuil_fiabilite_elevee"] / 100,
		"cost_insufficient_share": settings["seuil_fiabilite_insuffisante"] / 100,
		"urgent_days": settings["horizon_urgent_jours"],
		"priority_days": settings["horizon_prioritaire_jours"],
	}
