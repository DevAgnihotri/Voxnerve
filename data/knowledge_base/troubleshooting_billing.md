---
doc_id: troubleshooting_billing
title: Billing and Payment Problems Guide
category: billing
version: 1.0
effective_date: 2026-01-01
owner: Billing Operations
---

# Billing and Payment Problems Guide

How to handle wrong charges, double billing, failed payments and late fees.

## Policy thresholds

| key | value | unit |
|---|---|---|
| billing_tolerance_inr | 50 | INR |

## Rules

### BIL-001 How an invoice is built
A normal monthly invoice is equal to the monthly price of the customer's plan. One-time charges such as installation or a replacement router are listed as separate lines on the invoice. If an invoice has no itemised extra line, the amount should match the plan price.

### BIL-002 Double billing
If the customer was charged twice for the same month, the duplicate invoice or payment is reversed. The money is returned within 5 working days to the original payment method.

### BIL-003 Unknown or extra charge
If the invoice amount is higher than the plan price and the extra amount has no itemised line, the charge is treated as a billing error. Create a billing adjustment for the extra amount only, not for the whole invoice, and tell the customer a corrected invoice will be issued.

### BIL-004 Tolerance for small differences
A difference of up to billing_tolerance_inr (50 INR) between the invoice and the plan price is accepted without an adjustment, because it can come from rounding or taxes. Explain the difference to the customer. A larger difference follows BIL-003.

### BIL-005 Late fee reversal
A late fee is reversed when the customer paid before the due date and the bank or UPI reference confirms it, or when the payment failed because of a fault on our side. Ask for the payment reference and create a ticket.

### BIL-006 Money deducted but payment not shown
When the money left the customer's account but the invoice still shows unpaid, the payment is reconciled within 3 working days. If it is not matched after that, refund the amount to the customer's account.

### BIL-007 Autopay failures
If autopay did not run, ask the customer to check the mandate in their bank app. Offer to send a manual payment link. Do not charge a late fee when the failure was caused by our autopay system.

### BIL-008 Disputed invoices
While a billing dispute is open, the disputed invoice is not treated as overdue for the refund rule REF-004. The dispute must be resolved within 7 working days.
