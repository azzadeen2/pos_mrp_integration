# -*- coding: utf-8 -*-

from odoo import models, fields, api, _
from odoo.exceptions import UserError


class MrpProduction(models.Model):
    """ Extends MRP Production model for creating manufacturing orders from POS
    orders."""
    _inherit = 'mrp.production'

    pos_order_id = fields.Many2one(
        'pos.order',
        string='POS Order',
        readonly=True,
        ondelete='restrict',
        help="The POS Order that triggered this Manufacturing Order."
    )
    pos_order_name = fields.Char(
        string='POS Order Reference',
        related='pos_order_id.name',
        readonly=True,
        store=True,
        help='Reference of the POS order'
    )
    pos_order_line_ids = fields.Many2many(
        comodel_name='pos.order.line',
        relation='mrp_production_pos_order_line_rel',
        column1='mrp_production_id',
        column2='pos_order_line_id',
        string='POS Order Lines',
        readonly=True,
        help='POS order lines that generated this Manufacturing Order (for traceability).',
    )

    def action_view_pos_order(self):
        """Action to view the POS order that created this MO"""
        self.ensure_one()
        if not self.pos_order_id:
            return False
        
        return {
            'name': _('POS Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'pos.order',
            'view_mode': 'form',
            'res_id': self.pos_order_id.id,
            'target': 'current',
        }

    def create_mrp_from_pos(self, products, pos_order_id=None, company_id=None):
        """ Function for creating manufacturing orders.
        
        Args:
            products: List of product dictionaries with id, qty, product_tmpl_id, pos_reference, uom_id
            pos_order_id: ID of the POS order (optional, for linking)
            company_id: ID of the company (optional, defaults to current user's company)
        
        Returns:
            List of created manufacturing order IDs
        """
        created_mo_ids = []
        if not products:
            return created_mo_ids

        # Use sudo to avoid depending on cashier permissions.
        company = company_id and self.env['res.company'].sudo().browse(company_id) or self.env.company
        company = company.sudo()
        pos_order = pos_order_id and self.env['pos.order'].sudo().browse(pos_order_id) or False

        # Aggregate quantities by product (one MO per product).
        qty_by_product = {}
        pos_ref = None
        for item in products:
            product = self.env['product.product'].sudo().browse(int(item['id']))
            if not product or not product.exists() or not product.to_make_mrp:
                continue
            qty = float(item.get('qty') or 0.0)
            if qty <= 0:
                continue
            qty_by_product[product.id] = qty_by_product.get(product.id, 0.0) + qty
            pos_ref = pos_ref or item.get('pos_reference')

        if not qty_by_product:
            return created_mo_ids

        warehouse = False
        if pos_order and pos_order.config_id and pos_order.config_id.picking_type_id and pos_order.config_id.picking_type_id.warehouse_id:
            warehouse = pos_order.config_id.picking_type_id.warehouse_id
        if not warehouse:
            warehouse = self.env['stock.warehouse'].sudo().search([('company_id', '=', company.id)], limit=1)
        if not warehouse or not warehouse.manu_type_id:
            raise UserError(_(
                'No manufacturing picking type found for company "%s". Please configure a warehouse/manufacturing operation type.'
            ) % company.display_name)

        for product_id, qty in qty_by_product.items():
            product = self.env['product.product'].sudo().with_company(company).browse(product_id)
            if product.type != 'product':
                raise UserError(_(
                    'Product "%s" is configured for POS manufacturing but is not a storable product.'
                ) % product.display_name)

            # Prefer standard BoM resolution (Odoo 17 API: _bom_find(products, ...)->defaultdict).
            bom = self.env['mrp.bom'].sudo()._bom_find(
                product,
                picking_type=warehouse.manu_type_id,
                company_id=company.id,
            )[product]
            if not bom or not bom.active:
                raise UserError(_(
                    'Product "%s" requires manufacturing but has no active Bill of Materials.'
                ) % product.display_name)

            # Idempotency: do not create duplicates for the same POS order + product.
            existing = False
            if pos_order:
                existing = self.env['mrp.production'].sudo().search([
                    ('pos_order_id', '=', pos_order.id),
                    ('product_id', '=', product.id),
                    ('company_id', '=', company.id),
                    ('state', 'not in', ('done', 'cancel')),
                ], limit=1)
            if existing:
                created_mo_ids.append(existing.id)
                continue

            vals = {
                'company_id': company.id,
                'product_id': product.id,
                'product_qty': qty,
                'product_uom_id': product.uom_id.id,
                'bom_id': bom.id,
                'picking_type_id': warehouse.manu_type_id.id,
                'location_src_id': warehouse.manu_type_id.default_location_src_id.id,
                'location_dest_id': warehouse.manu_type_id.default_location_dest_id.id,
                'origin': pos_order.pos_reference if pos_order else (pos_ref and ('POS-%s' % pos_ref) or False),
                'pos_order_id': pos_order.id if pos_order else False,
            }

            mo = self.env['mrp.production'].sudo().with_company(company).create(vals)
            # Use standard workflow to generate moves and reserve components.
            mo.action_confirm()
            if mo.move_raw_ids:
                mo.move_raw_ids._action_assign()

            created_mo_ids.append(mo.id)

        return created_mo_ids
