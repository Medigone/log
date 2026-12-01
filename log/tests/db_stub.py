"""Substitution temporaire de `frappe.db` dans les tests unitaires, sans perdre la vraie connexion."""

from contextlib import contextmanager

import frappe

_MISSING = object()


@contextmanager
def fake_db(db):
	"""Remplace `frappe.local.db` par `db`, puis restaure la connexion d'origine (ou l'absence de
	connexion hors site). `patch.object(..., create=True)` la supprimait à la sortie sous bench."""
	try:
		original = frappe.local.db
	except (AttributeError, RuntimeError):
		original = _MISSING
	frappe.local.db = db
	try:
		yield db
	finally:
		if original is _MISSING:
			try:
				del frappe.local.db
			except (AttributeError, RuntimeError):
				pass
		else:
			frappe.local.db = original
