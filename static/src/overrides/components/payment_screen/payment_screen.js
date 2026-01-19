/** @odoo-module **/
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";

// Patch the PaymentScreen for *UX-only* validation.
// The backend enforces POS → MRP and creates Manufacturing Orders server-side.
patch(PaymentScreen.prototype, {
    /**
     * Validate manufacturing requirements before payment
     * Returns error message if validation fails, null if validation passes
     */
    _validateManufacturingRequirements() {
        const order = this.currentOrder;
        const orderLines = order.get_orderlines();
        const errors = [];
        
        for (let line of orderLines) {
            if (line.product && line.product.to_make_mrp) {
                // Check if product is storable
                if (line.product.type !== 'product') {
                    errors.push(_t('Product "%s" is configured for POS manufacturing but is not a storable product.', line.product.name));
                    continue;
                }
                
                // Check if product has BoM
                if (!line.product.bom_count || line.product.bom_count === 0) {
                    errors.push(_t('Product "%s" requires manufacturing but has no Bill of Materials. Please create a BoM before selling this product through POS.', line.product.name));
                }
            }
        }
        
        if (errors.length > 0) {
            return errors.join('\n');
        }
        return null;
    },

    /**
     * Override the function validateOrder to add pre-payment validation
     */
    async validateOrder(isForceValidate) {
        // Validate manufacturing requirements BEFORE payment
        const validationError = this._validateManufacturingRequirements();
        if (validationError) {
            this.showPopup('ErrorPopup', {
                title: _t('Cannot Process POS Order'),
                body: _t('Cannot process POS order with manufacturing products:\n\n%s\n\nPlease fix the issues before payment.', validationError),
            });
            return;
        }
        
        // Continue with standard validation
        if(this.pos.config.cash_rounding) {
            if(!this.pos.get_order().check_paymentlines_rounding()) {
                this.showPopup('ErrorPopup', {
                    title: _t('Rounding error in payment lines'),
                    body: _t("The amount of your payment lines must be rounded to validate the transaction."),
                });
                return;
            }
        }
        
        if (await this._isOrderValid(isForceValidate)) {
            // Remove pending payments before finalizing the validation
            for (let line of this.paymentLines) {
                if (!line.is_done()) this.currentOrder.remove_paymentline(line);
            }
            await this._finalizeValidation();
        }
    }
});
