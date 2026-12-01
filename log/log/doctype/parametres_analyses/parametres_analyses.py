# Copyright (c) 2026, IntraPro and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from log.services import analytics_settings


class ParametresAnalyses(Document):
	def validate(self):
		analytics_settings.validate(analytics_settings.resolve(self.as_dict(), clamp=False))
