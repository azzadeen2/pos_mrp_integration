# -*- coding: utf-8 -*-

from collections import defaultdict

from odoo import models, fields, api, _
from odoo.exceptions import UserError


class PosOrder(models.Model):
    """Extend POS Order to link with Manufacturing Orders"""
    _inherit = 'pos.order'

    manufacturing_order_ids = fields.One2many(
        'mrp.production',
        'pos_order_id',
        string='Manufacturing Orders',
        readonly=True,
        help='Manufacturing Orders created from this POS order'
    )
    manufacturing_order_count = fields.Integer(
        string='MO Count',
        compute='_compute_manufacturing_order_count',
        store=True,
        help='Number of Manufacturing Orders created from this POS order'
    )

    @api.depends('manufacturing_order_ids')
    def _compute_manufacturing_order_count(self):
        """Compute the count of manufacturing orders"""
        for order in self:
            order.manufacturing_order_count = len(order.manufacturing_order_ids)

    def _pos_mrp_get_warehouse(self):
        """Derive warehouse from POS config (multi-branch safe)."""
        self.ensure_one()
        picking_type = self.config_id.picking_type_id
        warehouse = picking_type.warehouse_id if picking_type and picking_type.warehouse_id else False
        if not warehouse:
            warehouse = self.env['stock.warehouse'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
        if not warehouse:
            raise UserError(_(
                'No warehouse found for company "%s". Please configure a warehouse.'
            ) % self.company_id.display_name)
        if not warehouse.manu_type_id:
            raise UserError(_(
                'No manufacturing operation type configured for warehouse "%s".'
            ) % warehouse.display_name)
        return warehouse

    def _pos_mrp_validate_and_create_mos(self):
        """
        Enforce POS → MRP integration server-side.

        - Cannot be bypassed (offline sync / RPC).
        - Creates one MO per manufactured product (quantities aggregated).
        - Uses standard MRP workflow (confirm + reserve).
        """
        self.ensure_one()

        # Only for finalized orders (paid/done/invoiced). Draft orders are not processed.
        if self.state not in ('paid', 'done', 'invoiced'):
            return

        # Multi-company safety: session/config must match order company.
        if self.session_id and self.session_id.company_id and self.session_id.company_id != self.company_id:
            raise UserError(_(
                'POS session company (%s) does not match order company (%s).'
            ) % (self.session_id.company_id.display_name, self.company_id.display_name))

        warehouse = self._pos_mrp_get_warehouse()
        company = self.company_id

        # Group POS lines by product for manufacturing products.
        qty_by_product = defaultdict(float)
        line_ids_by_product = defaultdict(list)

        for line in self.lines:
            product = line.product_id
            if not product or not product.to_make_mrp:
                continue
            if line.qty <= 0:
                continue
            qty_by_product[product.id] += line.qty
            line_ids_by_product[product.id].append(line.id)

        if not qty_by_product:
            return

        MrpProduction = self.env['mrp.production'].sudo().with_company(company)

        for product_id, qty in qty_by_product.items():
            product = self.env['product.product'].sudo().with_company(company).browse(product_id)
            if product.type != 'product':
                raise UserError(_(
                    'Product "%s" is configured for POS manufacturing but is not a storable product.'
                ) % product.display_name)

            bom = self.env['mrp.bom'].sudo()._bom_find(
                product,
                picking_type=warehouse.manu_type_id,
                company_id=company.id,
            )[product]
            if not bom or not bom.active:
                raise UserError(_(
                    'Product "%s" requires manufacturing but has no active Bill of Materials.'
                ) % product.display_name)

            # Idempotency: avoid duplicates on resync.
            existing = MrpProduction.search([
                ('pos_order_id', '=', self.id),
                ('product_id', '=', product.id),
                ('company_id', '=', company.id),
                ('state', 'not in', ('done', 'cancel')),
            ], limit=1)
            if existing:
                # Keep traceability mapping up-to-date.
                if line_ids_by_product.get(product.id):
                    existing.write({
                        'pos_order_line_ids': [(6, 0, line_ids_by_product[product.id])],
                    })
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
                'origin': self.pos_reference or self.name,
                'pos_order_id': self.id,
                'pos_order_line_ids': [(6, 0, line_ids_by_product.get(product.id, []))],
            }

            mo = MrpProduction.create(vals)
            mo.action_confirm()
            if mo.move_raw_ids:
                mo.move_raw_ids._action_assign()

    def _process_saved_order(self, draft):
        """
        Hook into the official POS backend flow (Odoo 17).

        This guarantees MOs are created when orders are paid/confirmed,
        and prevents bypassing the integration via offline sync or RPC.
        """
        res = super()._process_saved_order(draft)
        if not draft:
            self._pos_mrp_validate_and_create_mos()
        return res

    def action_view_manufacturing_orders(self):
        """Action to view manufacturing orders created from this POS order"""
        self.ensure_one()
        return {
            'name': _('Manufacturing Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'mrp.production',
            'view_mode': 'tree,form',
            'domain': [('id', 'in', self.manufacturing_order_ids.ids)],
            'context': {'create': False},
        }
