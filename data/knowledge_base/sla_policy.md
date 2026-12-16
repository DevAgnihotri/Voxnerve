---
doc_id: sla_policy
title: Service Level Agreement and Compensation Slabs
category: sla
version: 1.0
effective_date: 2026-01-01
owner: Network Operations
---

# Service Level Agreement and Compensation Slabs

This policy sets how quickly service must be restored for each plan and what extra compensation applies when the target is missed.

## Policy thresholds

| key | value | unit |
|---|---|---|
| sla_breach_extra_percent | 15 | percentage points added to the refund |

## Rules

### SLA-001 Restoration time by plan
Each plan has a maximum restoration time in hours. Service must be restored within this time after an outage starts.

| plan_id | sla_hours |
|---|---|
| BASIC-30 | 72 |
| STD-100 | 48 |
| PRO-300 | 36 |
| GIG-1000 | 24 |
| BIZ-500 | 12 |
| BIZ-PLUS | 8 |

### SLA-002 What is an SLA breach
An SLA breach happens when one single outage lasts longer than the sla_hours of the customer's plan. Several short outages do not add up to a breach. The duration is measured from the start time and end time in the outage log.

### SLA-003 SLA credit for premium and business customers
Only customers in the premium and business segments get SLA credit. When an SLA breach happened in the outages that are used for the refund, add sla_breach_extra_percent (15) percentage points to the refund percentage from REF-006. Standard customers receive best-effort service and do not get this extra amount.

### SLA-004 Technician visit after a breach
After an SLA breach the customer must be offered a technician visit within 24 hours, and the account is marked for a follow-up call after the repair.

### SLA-005 Planned maintenance
Planned maintenance with a prior notice to customers is not counted as an outage for SLA or for refunds. In the outage log such events have the cause maintenance.

### SLA-006 Outages without an end time
If an outage has no end time yet, it is still ongoing. Do not calculate a breach or a refund from it. Tell the customer the issue is being fixed and pass the case to a human agent if it has been running longer than the plan's sla_hours.
