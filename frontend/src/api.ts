// All talking to the backend lives here. Components never call fetch() directly.
// The address comes from frontend/.env (VITE_API_URL), default = the FastAPI server on your own PC.
const BASE: string = import.meta.env.VITE_API_URL ?? "http://localhost:8003";

export type RunSummary = {
  run_id: string; customer_id: string | null; message: string; intent: string | null; sentiment: string | null; urgency: string | null;
  route: string | null; priority: number; decision: string | null; amount_inr: number | null; needs_human: boolean | null;
  evaluator: string | null; evaluator_score: number | null; status: string; ticket_id: string | null; approval_id: string | null;
  refund_id: string | null; paused: boolean; loops: number; created_at: string; ms_total: number;
};
export type TraceEvent = { agent: string; summary: string; ms: number };
export type Span = { name: string; ms: number; summary?: string; model?: string; tokens_in?: number; tokens_out?: number; children?: Span[] };
export type RunDetail = RunSummary & {
  draft: { decision: string; amount_inr: number | null; needs_human: boolean; reasons: string[]; cited_rule_ids: string[]; customer_reply: string; reply_source: string } | null;
  verdict: { verdict: string; score: number; issues: { check: string; severity: string; message: string }[] } | null;
  evidence: { facts: { fact: string; source: string }[]; rule_ids: string[]; gaps: string[] };
  trace: TraceEvent[]; spans: Span; cost_line: string; error?: string;
};
export type Approval = {
  approval_id: string; run_id: string; status: string; reviewer: string | null;
  proposed_action: { kind: string; customer_id: string; amount_inr: number | null; refund_id: string | null; senior_required: boolean; reasons: string[]; cited_rule_ids: string[]; customer_reply: string; evaluator_score: number };
};
export type Analytics = {
  runs: number; by_status: Record<string, number>; by_intent: Record<string, number>; by_decision: Record<string, number>;
  auto_resolve_rate: number; human_handoff_rate: number; pending_approvals: number; avg_evaluator_score: number | null; avg_loops: number; avg_agent_ms: number;
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, { headers: { "Content-Type": "application/json" }, ...init });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = body.detail;
    throw new Error(typeof d === "string" ? d : d?.message ?? (Array.isArray(d) ? d.map((x: { msg: string }) => x.msg).join("; ") : `HTTP ${res.status}`));
  }
  return body as T;
}

export const api = {
  inbox: () => call<RunSummary[]>("/inbox"),
  run: (id: string) => call<RunDetail>(`/runs/${id}`),
  approvals: (status = "pending") => call<Approval[]>(`/approvals?status=${status}`),
  analytics: () => call<Analytics>("/analytics/summary"),
  submit: (message: string, customer_id: string | null) =>
    call<{ run_id: string; status: string }>("/tickets/submit", { method: "POST", body: JSON.stringify({ message, customer_id: customer_id || null, request_id: "ui-" + crypto.randomUUID().slice(0, 12) }) }),
  decide: (approval_id: string, decision: "approved" | "rejected", reviewer: string, role: "reviewer" | "senior") =>
    call<RunSummary>(`/approvals/${approval_id}/decision`, { method: "POST", body: JSON.stringify({ decision, reviewer, role }) }),
};
