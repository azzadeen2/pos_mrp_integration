# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ProductTemplate(models.Model):
    """ Inheriting 'product.template' for adding custom field and functionality.
    """
    _inherit = 'product.template'

    to_make_mrp = fields.Boolean(
        string='To Create MRP Order',
        default=False,
        help="If checked, selling this product through POS will automatically create a Manufacturing Order. "
             "Product must be a Storable Product with a valid Bill of Materials.")

    @api.onchange('to_make_mrp')
    def onchange_to_make_mrp(self):
        """ Raise validation error if bom is not set in 'product.template'."""
        if self.to_make_mrp:
            if not self.bom_count:
                raise ValidationError(_(
                    'Please set Bill of Material for this product.'))
            if self.type != 'product':
                raise ValidationError(_(
                    'Product must be a Storable Product (type = product) to create MRP orders from POS.'))

    @api.constrains('to_make_mrp', 'type', 'bom_ids')
    def _check_to_make_mrp_requirements(self):
        """Validate that products with to_make_mrp have required configuration"""
        for product in self:
            if product.to_make_mrp:
                # Must be a storable product
                if product.type != 'product':
                    raise ValidationError(_(
                        'Product "%s" cannot create MRP orders from POS: '
                        'It must be a Storable Product (type = product).'
                    ) % product.name)
                
                # Must have at least one active BoM
                active_boms = product.bom_ids.filtered(lambda b: b.active)
                if not active_boms:
                    raise ValidationError(_(
                        'Product "%s" cannot create MRP orders from POS: '
                        'No active Bill of Materials found. Please create a BoM first.'
                    ) % product.name)