# POS → MRP Integration (Odoo 17) — `pos_mrp_integration`

## Overview

`pos_mrp_integration` integrates **Point of Sale (POS)** with **Manufacturing (MRP)** in **Odoo 17**.

When a POS order containing “manufacture-from-POS” products is paid/confirmed, the module **automatically creates Manufacturing Orders (MOs)**, links them back to the POS order, and relies on Odoo’s standard MRP workflow for stock/costing/traceability.

Key principles:
- **Backend-enforced**: MO creation is executed on the server during POS order processing (not only via UI code), preventing bypass via offline sync/RPC.
- **Cashier UX**: POS UI blocks payment early with clear errors when configuration is invalid (e.g., missing BoM).
- **No manual MO creation for POS sales**: POS users don’t need MO create rights; the server creates MOs with elevated permissions.

---

## Requirements Coverage (Mapping)

### Product Configuration (Manufacturing from POS)
- **Implemented**: `product.template.to_make_mrp` (Boolean) to mark products that trigger manufacturing from POS.
- **Validation**:
  - Product must be **storable** (`type = 'product'`)
  - Product must have at least one **active BoM**

### POS Constraints & Validation
- **POS payment is blocked** (cashier sees a clear error) if:
  - Product is flagged `to_make_mrp`
  - and **no BoM exists** (or product is not storable)

### POS Order Integration
- On POS order paid/confirmed:
  - **Automatically creates Manufacturing Orders**
  - **Grouping decision**: one MO per product (quantities aggregated)
  - MO includes:
    - Product, quantity, BoM
    - Reference/link to POS order (`pos_order_id`)
    - Company
    - Manufacturing picking type + source/destination locations (from the warehouse)

### Manufacturing Order Lifecycle
- Initial state choice: **Confirmed**
  - MOs are created and then confirmed via `action_confirm()` (standard workflow)
  - Reservation is attempted (`move_raw_ids._action_assign()`)
- Completion of MO (done) follows standard Odoo MRP:
  - raw materials consumed, finished product produced
  - inventory and costing updated according to your stock valuation/accounting configuration
  - MO remains linked to its POS order

### Stock & Costing Behavior
- Uses standard Odoo MRP-generated moves (no manual move crafting).
- If automated valuation/accounting is enabled, Odoo will generate the corresponding accounting entries.

### Multi-Company & Multi-Branch (Warehouse)
- Ensures POS session company matches the POS order company.
- Chooses the manufacturing context from the **POS configuration’s picking type warehouse** (fallback to the first company warehouse if not set).

---

## Module Structure

```
pos_mrp_integration/
├── __init__.py
├── __manifest__.py
├── models/
│   ├── __init__.py
│   ├── product_template.py
│   ├── product_product.py
│   ├── pos_session.py
│   ├── pos_order.py
│   └── mrp_production.py
├── views/
│   ├── product_template_views.xml
│   ├── pos_order_views.xml
│   └── mrp_production_views.xml
├── security/
│   └── ir.model.access.csv
└── static/src/overrides/components/payment_screen/
    └── payment_screen.js
```

---

## Integration Flow (End-to-End)

### 1) Configure Products

1. Make product available in POS.
2. Enable `To Create MRP Order` (`to_make_mrp = True`).
3. Ensure:
   - Product type is **Storable** (`type = product`)
   - At least one **active BoM** exists (company-aware)

Files:
- `models/product_template.py`
- `models/product_product.py` (onchange UX at variant level)
- `views/product_template_views.xml`

### 2) POS Frontend (Cashier UX)

Before payment, the POS payment screen validates each order line:
- If `to_make_mrp` is enabled:
  - Product must be storable
  - Product must have BoM (`bom_count > 0`)

If invalid, the cashier sees a clear error and cannot proceed with payment.

Files:
- `static/src/overrides/components/payment_screen/payment_screen.js`
- `models/pos_session.py` (ensures required fields are loaded into POS)

### 3) Backend POS Processing (Source of Truth)

When the POS order is saved and finalized server-side, this module enforces manufacturing:
- Runs inside the standard Odoo 17 POS backend flow by extending `pos.order._process_saved_order()`.
- Identifies manufactured products (`to_make_mrp=True`) in POS lines.
- Validates again server-side (cannot be bypassed):
  - storable product
  - active BoM exists
  - session company matches order company
- Creates MOs and confirms them (`action_confirm`), then attempts reservation.

File:
- `models/pos_order.py`

### 4) Manufacturing Orders Created (Design: Grouped by Product)

**Design decision: group by product**
- One MO per product (aggregated quantity across POS order lines).
- Rationale:
  - reduces MO clutter
  - supports batch production
  - still maintains traceability via POS references and linked POS lines

Idempotency:
- Prevents duplicate MOs if the POS order is re-sent (offline sync / retry) by searching for an existing MO for:
  - `(pos_order_id, product_id, company_id)` where state is not done/cancel.

Traceability:
- MO links back to POS order via `mrp.production.pos_order_id`.
- MO links to the contributing POS lines via `mrp.production.pos_order_line_ids`.

Files:
- `models/pos_order.py`
- `models/mrp_production.py` (fields + helper method retained)

---

## Data Model Extensions

### Product
- `product.template.to_make_mrp` (Boolean)

### POS Order
- `pos.order.manufacturing_order_ids` (One2many to `mrp.production.pos_order_id`)
- `pos.order.manufacturing_order_count` (computed)

### Manufacturing Order
- `mrp.production.pos_order_id` (Many2one to `pos.order`)
- `mrp.production.pos_order_name` (related char)
- `mrp.production.pos_order_line_ids` (Many2many to `pos.order.line`)

---

## Views / UX

### Product form
Adds the `to_make_mrp` toggle (only visible for POS-available products).

### POS order form
Shows MO count in header + a notebook page listing linked MOs.

### MO form
Shows the POS order link / stat button for navigation.

Files:
- `views/product_template_views.xml`
- `views/pos_order_views.xml`
- `views/mrp_production_views.xml`

---

## Security Model (Manual MO creation not required for POS)

Goal: POS cashiers should not be required to manually create Manufacturing Orders.

- POS users (`point_of_sale.group_pos_user`) have:
  - read-only access to `mrp.production`
  - no create/write permissions (so they aren’t expected to “fix it manually”)
- Manufacturing orders are created server-side using elevated permissions (`sudo()`).

File:
- `security/ir.model.access.csv`

---

## Assumptions & Limitations

### Assumptions
- Products marked `to_make_mrp` are intended to be manufactured and have valid BoMs.
- Warehouse manufacturing operation type (`warehouse.manu_type_id`) is configured.
- Standard Odoo MRP workflow is used for production steps.

### Limitations / Notes
- This module **does not automatically complete production**. It creates and confirms MOs; production teams still process and mark done.
- “No negative stock issues” depends on your Odoo stock rules and availability:
  - The module attempts reservation; it does not currently block POS sales based on component availability.
  - If you want strict enforcement, add a pre-check for component availability before allowing payment.
- “Manufactured Product” is enforced via **storable + active BoM**. If you require specific routes (Manufacture/MTO), add route validation.

---

## Installation

1. Copy `pos_mrp_integration` into your addons path.
2. Update Apps list.
3. Install **POS MRP Integration**.

---

## Configuration Checklist

### Required
- Configure at least one warehouse for each company.
- Ensure the warehouse has a manufacturing operation type (`manu_type_id`).
- Create and activate BoMs for manufactured products.
- In product:
  - enable `Available in POS`
  - enable `To Create MRP Order`

### Recommended (Multi-Branch)
- Ensure POS configuration has the correct **picking type** set, so the module can derive the correct warehouse/locations.

---

## Test Plan (Acceptance Tests)

### 1) Block sale when BoM missing
1. Set `to_make_mrp=True` for a POS product with **no BoM**.
2. Add it to a POS order and try to pay.
3. Expected:
   - payment is blocked
   - cashier sees a clear error message

### 2) Valid product creates MO on payment
1. Product: storable + active BoM + `to_make_mrp=True`
2. Create a POS order and pay.
3. Expected:
   - MO(s) created and linked to the POS order
   - MO is confirmed and components are reserved where possible

### 3) Grouping behavior
1. Add the same manufactured product twice (two lines) and pay.
2. Expected:
   - one MO for that product with aggregated quantity
   - `pos_order_line_ids` links to both contributing lines

### 4) Multi-company
1. Create POS order in Company A.
2. Expected:
   - MO company is Company A
   - warehouse/locations are derived from Company A / POS config

### 5) Offline/resync idempotency
1. Trigger a resync scenario (re-sending the same POS order).
2. Expected:
   - no duplicate MO created for the same POS order + product

---

## Key Design Decisions (Summary)

- **One MO per product (aggregated)**: fewer MOs, better for batch production; traceability maintained through POS links.
- **Auto-confirm**: ensures standard MRP move generation and immediate reservation attempt; production can start quickly.
- **Backend enforcement**: server-side hook prevents bypass and ensures data integrity.

