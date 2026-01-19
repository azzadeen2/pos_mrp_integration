# -*- coding: utf-8 -*-

from odoo import models


class PosSession(models.Model):
    _inherit = 'pos.session'

    def _loader_params_product_product(self):
        """
        Ensure POS loads manufacturing-related fields for UX validation.

        Backend enforcement is done server-side during order processing;
        this is only to provide immediate cashier feedback in the POS UI.
        """
        params = super()._loader_params_product_product()
        fields_to_load = params.get('search_params', {}).get('fields', [])

        for field_name in ('to_make_mrp', 'bom_count', 'type'):
            if field_name not in fields_to_load:
                fields_to_load.append(field_name)

        return params

