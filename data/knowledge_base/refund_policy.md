---
doc_id: refund_policy
title: Outage Refund and Compensation Policy
category: refund
version: 1.0
effective_date: 2026-01-01
owner: Customer Care Policy Team
---

# Outage Refund and Compensation Policy

This policy explains when a broadband customer can get a refund after repeated service outages, how much the refund is, and who must approve it.

## Policy thresholds

| key | value | unit |
|---|---|---|
| min_outages | 3 | outages |
| window_days | 7 | days |
| claim_window_days | 30 | days |
| refund_percent_3_to_4_outages | 25 | percent of monthly plan price |
| refund_percent_5_plus_outages | 40 | percent of monthly plan price |
| auto_approve_limit_inr | 500 | INR |

## Rules

### REF-001 Scope of this policy
This policy covers refunds for loss of broadband service caused by network outages that are recorded in the outage log. It does not cover slow speed, router faults or billing errors. Those cases follow the troubleshooting rules (TRB) and the billing rules (BIL).

### REF-002 Eligibility: repeated outages
A customer is eligible for an outage refund when at least min_outages (3) qualifying outages fall inside any rolling window of window_days (7) days. One or two outages in a week are not enough for a refund. For those cases the agent should help the customer with troubleshooting and note the outages on the account.

### REF-003 What counts as a qualifying outage
A qualifying outage is an entry in the outage log for the customer's city that started while the customer's subscription was active. Outages of every severity count. Outages whose cause is maintenance are excluded, because planned maintenance is announced to customers in advance.

### REF-004 Overdue invoices block refunds
If the customer has any invoice with status overdue, no refund may be approved until that invoice is paid. An invoice that is unpaid but not yet past its due date does not block a refund. The agent should tell the customer to clear the overdue amount and then raise the claim again inside the claim window.

### REF-005 Claim window and cancelled subscriptions
A refund claim must be raised within claim_window_days (30) days of the outages it is based on. A customer whose subscription is already cancelled can still claim for outages that happened while the subscription was active, as long as the cancellation was within the last 30 days. Every claim from a cancelled subscription needs senior review (see ESC-005).

### REF-006 Refund amount
The refund is a percentage of the customer's monthly plan price. Use refund_percent_3_to_4_outages (25 percent) when the densest 7-day window has 3 or 4 qualifying outages, and refund_percent_5_plus_outages (40 percent) when it has 5 or more. Premium and business customers get an extra amount when an SLA breach happened (see SLA-003). Round the final amount half up to the nearest whole rupee.

### REF-007 Approval limit
A refund up to auto_approve_limit_inr (500 INR) goes to the normal approval queue, where one reviewer can approve it. A refund above 500 INR must be reviewed by a senior reviewer before it is approved (see ESC-003).

### REF-008 Promotional plan
The BASIC-30 plan is a promotional plan and is not eligible for cash refunds. Offer a 2-day service extension instead and explain this politely to the customer.

### REF-009 One refund per outage group
Outages that have already been compensated cannot be claimed again. The billing system rejects a second refund for the same customer and the same group of outages, using an idempotency key.

### REF-010 How and when the money is returned
An approved refund is credited to the customer's next invoice or to the original payment method within 7 working days. The agent must never promise a refund before it has been approved.
