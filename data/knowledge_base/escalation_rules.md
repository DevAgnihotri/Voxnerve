---
doc_id: escalation_rules
title: Escalation and Human Review Rules
category: escalation
version: 1.0
effective_date: 2026-01-01
owner: Customer Care Management
---

# Escalation and Human Review Rules

These rules say when an AI agent must stop and hand the case to a human, and when a case only needs special handling.

## Policy thresholds

| key | value | unit |
|---|---|---|
| escalation_ticket_count | 5 | tickets |
| escalation_window_days | 30 | days |
| duplicate_window_days | 7 | days |

## Rules

### ESC-001 Legal or regulator threats
If the customer mentions legal action, a lawyer, a consumer court, a legal notice, or a complaint to a regulator, hand the case to a human agent at once. The AI agent must not argue, apologise for liability, or promise anything.

### ESC-002 Too many recent tickets
If the customer has raised escalation_ticket_count (5) or more tickets in the last escalation_window_days (30) days, the case is escalated to a human team lead. This is a sign that earlier fixes did not work.

### ESC-003 Refund above the approval limit
A refund above 500 INR needs a senior reviewer. The draft is prepared as usual but marked as needing senior human review (see REF-007).

### ESC-004 Abusive or threatening language
If the customer is abusive or threatening, keep the reply calm and short, do not take any action on the account, and pass the case to a human agent.

### ESC-005 Cancelled subscription claims
Any refund claim from a cancelled subscription needs senior review, even when the amount is small (see REF-005).

### ESC-006 Low confidence or conflicting facts
If the language model confidence is low, or the customer's message and the account records contradict each other, do not decide automatically. Pass the case to a human agent with a short summary of what is unclear.

### ESC-007 Checker keeps failing
When the evaluator rejects the draft again after the maximum number of revision loops, stop the loop and send the case to a human agent with the evaluator's feedback.

### ESC-008 Duplicate complaints
If the customer already has an open ticket about the same problem from the last duplicate_window_days (7) days, do not open a new case. Link the new message to the open ticket, tell the customer that the issue is already being worked on, and share the existing ticket number.

### ESC-009 Priority handling for business and premium customers
Cases from business and premium customers with an outage longer than the SLA are placed at the top of the human queue, and a human agent should call the customer within 2 hours.
