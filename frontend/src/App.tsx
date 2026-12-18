import React, { useCallback, useEffect, useState } from "react";
import { api, Analytics, Approval, RunDetail, RunSummary, Span } from "./api";

type Tab = "inbox" | "detail" | "approvals" | "analytics";

const COLORS: Record<string, string> = {
  negative: "bg-rose-500/20 text-rose-300 border border-rose-500/30",
  neutral: "bg-slate-500/20 text-slate-300 border border-slate-500/30",
  positive: "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30",
  high: "bg-rose-500/20 text-rose-300 border border-rose-500/30",
  medium: "bg-amber-500/20 text-amber-300 border border-amber-500/30",
  low: "bg-slate-500/20 text-slate-300 border border-slate-500/30",
  awaiting_approval: "bg-amber-500/20 text-amber-300 border border-amber-500/30",
  executed: "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30",
  auto_resolved: "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30",
  handed_to_human: "bg-fuchsia-500/20 text-fuchsia-300 border border-fuchsia-500/30",
  rejected: "bg-slate-500/20 text-slate-300 border border-slate-500/30",
  running: "bg-indigo-500/20 text-indigo-300 border border-indigo-500/30",
  pass: "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30",
  fail: "bg-rose-500/20 text-rose-300 border border-rose-500/30",
};

const Badge = ({ text }: { text: string | null }) =>
  text ? (
    <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-medium tracking-wide ${COLORS[text] ?? "bg-slate-500/20 text-slate-300 border border-slate-500/30"}`}>
      {text.replace(/_/g, " ")}
    </span>
  ) : null;

const Card = ({ title, children, className = "" }: { title?: string; children: React.ReactNode; className?: string }) => (
  <div className={`animate-fade-up rounded-2xl border border-white/15 bg-zinc-950 p-5 shadow-2xl ${className}`}>
    {title && <h2 className="mb-3 text-xs font-semibold uppercase tracking-widest text-amber-400">{title}</h2>}
    {children}
  </div>
);

function usePoll<T>(loader: () => Promise<T>, ms: number, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => loader().then((d) => { setData(d); setError(null); }).catch((e: Error) => setError(e.message)), deps); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load(); const t = setInterval(load, ms); return () => clearInterval(t); }, [load, ms]);
  return { data, error, reload: load };
}

const SCENARIOS = [
  { label: "C1042 · 3 Outages Refund (₹150)", cust: "C1042", msg: "Mera internet is hafte teesri baar band hua. Refund chahiye. Customer ID C1042." },
  { label: "C1044 · Overdue Bill Blocks Refund", cust: "C1044", msg: "Internet kept going down this week, please refund me. Customer ID C1044." },
  { label: "C1045 · 6 Complaints + Legal Threat", cust: "C1045", msg: "This is my sixth complaint. Nobody solves my problem. I will take legal action. Customer ID C1045." },
  { label: "C1046 · Premium SLA Breach (₹400)", cust: "C1046", msg: "As a premium customer I had a 40 hour outage plus two more this week. I expect compensation. Customer ID C1046." },
  { label: "C1047 · Duplicate Open Ticket", cust: "C1047", msg: "My internet is still not working since yesterday, please fix it. Customer ID C1047." },
  { label: "C1048 · Overcharged Bill (₹700)", cust: "C1048", msg: "My bill is Rs 1299 but my plan is Rs 599. Why is there an extra charge? Customer ID C1048." },
  { label: "C1049 · Business ₹2000 (Senior Only)", cust: "C1049", msg: "Our office internet failed five times this week. We want a full refund. Customer ID C1049." },
  { label: "C1051 · Plan Upgrade FAQ", cust: "C1051", msg: "Hi, how can I upgrade to the 300 mbps plan? Customer ID C1051." },
];

const SCENARIO_COLORS = [
  "bg-orange-500 hover:bg-orange-400 border-orange-400",
  "bg-blue-600 hover:bg-blue-500 border-blue-400",
  "bg-amber-500 hover:bg-amber-400 border-amber-400",
  "bg-sky-600 hover:bg-sky-500 border-sky-400",
];
function Inbox({ onOpen }: { onOpen: (id: string) => void }) {
  const { data, error, reload } = usePoll(api.inbox, 3000);
  const [msg, setMsg] = useState("");
  const [cust, setCust] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const runSubmit = async (message: string, customerId: string) => {
    setBusy(true); setErr(null);
    try {
      const r = await api.submit(message, customerId.trim().toUpperCase() || null);
      setMsg(""); await reload(); onOpen(r.run_id);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const submit = () => runSubmit(msg, cust);

  return (
    <div className="space-y-5">
      <Card title="Dispatch a customer complaint">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <span className="mr-1 text-xs font-medium text-slate-400">One-click scenarios:</span>
          {SCENARIOS.map((s, idx) => (
            <button
              key={s.cust}
              disabled={busy}
              onClick={() => { setMsg(s.msg); setCust(s.cust); runSubmit(s.msg, s.cust); }}
              className={`rounded-full border px-3 py-1 text-xs font-semibold text-white shadow-md transition-all duration-200 hover:-translate-y-0.5 disabled:opacity-40 ${SCENARIO_COLORS[idx % SCENARIO_COLORS.length]}`}
            >
              {s.label}
            </button>
          ))}
        </div>
        <textarea
          className="w-full rounded-xl border border-white/10 bg-slate-950/60 p-3 text-sm text-slate-100 placeholder-slate-500 outline-none transition focus:border-indigo-400/60 focus:ring-2 focus:ring-indigo-500/20"
          rows={3}
          value={msg}
          onChange={(e) => setMsg(e.target.value)}
          placeholder="e.g. Mera internet is hafte teesri baar band hua. Refund chahiye. Customer ID C1042"
        />
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <input
            className="w-44 rounded-xl border border-white/10 bg-slate-950/60 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 outline-none transition focus:border-indigo-400/60"
            value={cust}
            onChange={(e) => setCust(e.target.value)}
            placeholder="Customer ID (optional)"
          />
          <button
            disabled={busy || msg.trim().length < 3}
            onClick={submit}
            className="animate-pulse-glow rounded-xl bg-gradient-to-r from-orange-500 via-amber-500 to-blue-600 px-5 py-2 text-sm font-bold text-white shadow-lg transition-all duration-200 hover:scale-[1.02] active:scale-[0.98] disabled:opacity-40"
          >
            {busy ? "Running Agents..." : "Run Autonomous Pipeline →"}
          </button>
          {err && <span className="text-sm text-rose-400">{err}</span>}
        </div>
      </Card>

      <Card title="Live Queue (waiting-for-human first, then by priority)">
        {error && <p className="mb-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300">Cannot reach API: {error}. Start with `uvicorn backend.api:app --port 8003`.</p>}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-white/10 text-[11px] uppercase tracking-wider text-slate-400">
              <tr><th className="py-2">Customer</th><th>Message</th><th>Intent</th><th>Mood</th><th>Urgency</th><th>Decision</th><th>Status</th><th>Prio</th></tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {(data ?? []).map((r: RunSummary) => (
                <tr key={r.run_id} onClick={() => onOpen(r.run_id)} className="cursor-pointer transition-colors hover:bg-white/[0.06]">
                  <td className="py-2.5 font-mono font-semibold text-indigo-300">{r.customer_id ?? "-"}</td>
                  <td className="max-w-xs truncate text-slate-300">{r.message}</td>
                  <td className="text-slate-300">{r.intent?.replace(/_/g, " ")}</td>
                  <td><Badge text={r.sentiment} /></td>
                  <td><Badge text={r.urgency} /></td>
                  <td className="font-medium text-slate-200">{r.decision?.replace(/_/g, " ")}{r.amount_inr ? ` · ₹${r.amount_inr}` : ""}</td>
                  <td><Badge text={r.status} /></td>
                  <td className="font-mono tabular-nums text-slate-400">{r.priority}</td>
                </tr>
              ))}
              {data && data.length === 0 && <tr><td colSpan={8} className="py-8 text-center text-slate-500">No runs yet. Click any scenario above to watch the agents work.</td></tr>}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

// ---------- Ticket detail (trace timeline + RAG narrative) ----------
function SpanRow({ s, depth = 0 }: { s: Span; depth?: number }) {
  return (
    <>
      <div className="flex items-center gap-2 py-0.5 text-xs" style={{ paddingLeft: depth * 18 }}>
        <span className="font-mono font-medium text-indigo-300">{s.name}</span>
        <span className="text-slate-500 tabular-nums">{Math.round(s.ms)} ms</span>
        {s.model && <span className="text-slate-400">· {s.model} ({s.tokens_in} in / {s.tokens_out} out)</span>}
      </div>
      {s.children?.map((c, i) => <SpanRow key={i} s={c} depth={depth + 1} />)}
    </>
  );
}

const AGENT_ROLES: Record<string, string> = {
  understanding: "Classified intent, mood, urgency & checked for duplicate tickets",
  supervisor: "Selected the optimal agent route & priority",
  investigation: "Queried SQLite DB (read-only MCP) + Hybrid RAG (BM25 + Qdrant + Cross-Encoder)",
  resolution: "Applied deterministic policy engine & drafted customer reply",
  evaluator: "Audited draft against policy rules & tone guidelines",
  execution: "Executed approved actions (refund, CRM log, email, ticket close)",
};

function formatSummary(agent: string, summary: string): string {
  if (!summary.includes("|")) return summary;
  const parts = summary.split("|").map((p) => p.trim());
  if (agent === "understanding" && parts.length >= 4) {
    const flags = parts[4] ? parts[4].replace(/^flags=/, "").replace(/[\[\]']/g, "") : "";
    return `Detected intent "${parts[0].replace(/_/g, " ")}" with ${parts[1]} mood and ${parts[2]} urgency for ${parts[3]}${flags ? ` (flags: ${flags.replace(/_/g, " ")})` : ""}.`;
  }
  return parts.join(" — ");
}

function Detail({ runId }: { runId: string | null }) {
  const { data, error } = usePoll<RunDetail | null>(() => (runId ? api.run(runId) : Promise.resolve(null)), 2000, [runId]);
  if (!runId) return <Card><p className="py-10 text-center text-slate-400">Pick a run from the Inbox or click a scenario to inspect its agent trace.</p></Card>;
  if (error) return <Card><p className="text-rose-400">{error}</p></Card>;
  if (!data) return <Card><div className="shimmer-bar h-16 rounded-xl" /></Card>;
  if (data.error) return <Card><p className="text-rose-400">Run failed: {data.error}</p></Card>;
  if (!data.trace) return <Card><div className="flex items-center gap-3 py-4"><span className="text-slate-200">Agents are processing...</span><Badge text="running" /></div></Card>;

  const scorePct = data.verdict ? Math.round(data.verdict.score * 100) : 0;
  const ragRules = data.evidence?.rule_ids ?? [];
  const factCount = data.evidence?.facts?.length ?? 0;

  return (
    <div className="space-y-5">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-sm font-bold text-indigo-300">{data.run_id}</span>
            {data.customer_id && <span className="rounded-lg bg-white/10 px-2.5 py-0.5 font-mono text-xs font-semibold text-white">{data.customer_id}</span>}
            {data.intent && <span className="rounded-lg bg-indigo-500/20 px-2.5 py-0.5 text-xs font-medium text-indigo-200">{data.intent.replace(/_/g, " ")}</span>}
            <Badge text={data.sentiment} />
            <Badge text={data.urgency} />
            <Badge text={data.status} />
          </div>
          <div className="flex items-center gap-4 text-xs text-slate-400">
            <span>Priority: <strong className="text-white">{data.priority}</strong></span>
            <span>Latency: <strong className="font-mono text-white tabular-nums">{Math.round(data.ms_total)} ms</strong></span>
          </div>
        </div>
        <p className="mt-3 rounded-xl border border-white/10 bg-slate-950/60 px-4 py-3 text-sm italic text-slate-200">“{data.message}”</p>
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-indigo-500/20 bg-indigo-500/10 px-4 py-2.5 text-xs text-indigo-200">
          <span className="font-semibold text-indigo-300">Pipeline Summary:</span>
          <span>
            Routed via <strong className="text-white">{data.route ?? "full"}</strong> → Investigation pulled{" "}
            <strong className="text-white">{factCount} DB facts</strong> &amp;{" "}
            <strong className="text-white">{ragRules.length} RAG policy rules</strong>{" "}
            {ragRules.length > 0 ? `(${ragRules.slice(0, 4).join(", ")}${ragRules.length > 4 ? "..." : ""})` : ""} →{" "}
            Decision: <strong className="text-white">{data.draft?.decision.replace(/_/g, " ") ?? "-"}</strong>.
          </span>
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Agent Execution Timeline" className="lg:col-span-2">
          <ol className="space-y-4">
            {data.trace.map((e, i) => (
              <li key={i} className="animate-fade-up flex items-start gap-3.5 rounded-xl border border-white/10 bg-white/[0.03] p-3.5" style={{ animationDelay: `${i * 75}ms` }}>
                <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-orange-500 to-blue-600 text-xs font-bold text-white shadow-md">
                  {i + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-bold capitalize text-white">{e.agent} Agent</span>
                      <span className="text-xs text-amber-300/90">· {AGENT_ROLES[e.agent] ?? "Processed step"}</span>
                    </div>
                    <span className="rounded-md bg-white/10 px-2 py-0.5 font-mono text-[11px] text-white tabular-nums">{Math.round(e.ms)} ms</span>
                  </div>
                  <p className="mt-1.5 text-sm leading-relaxed text-slate-200">{formatSummary(e.agent, e.summary)}</p>
                </div>
              </li>
            ))}
          </ol>
          <div className="mt-4 border-t border-white/10 pt-3 text-xs text-slate-400">{data.cost_line}</div>
          <details className="mt-2">
            <summary className="cursor-pointer text-xs font-medium text-indigo-300 hover:text-indigo-200">Inspect Span Tree</summary>
            <div className="mt-2 rounded-xl border border-white/10 bg-slate-950/60 p-3"><SpanRow s={data.spans} /></div>
          </details>
        </Card>

        <div className="space-y-5">
          <Card title="Resolution Draft">
            {data.draft ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xl font-bold capitalize text-white">{data.draft.decision.replace(/_/g, " ")}</span>
                  {data.draft.amount_inr ? <span className="rounded-lg bg-emerald-500/20 px-2.5 py-0.5 text-sm font-bold text-emerald-300 border border-emerald-500/30">₹{data.draft.amount_inr}</span> : null}
                  {data.draft.needs_human && <Badge text="handed_to_human" />}
                </div>
                <div className="my-3 rounded-xl border border-indigo-400/20 bg-indigo-500/10 p-3 text-sm text-slate-100">{data.draft.customer_reply}</div>
                {data.draft.cited_rule_ids.length > 0 && (
                  <div className="mb-2 flex flex-wrap gap-1.5">
                    {data.draft.cited_rule_ids.map((id) => (
                      <span key={id} className="rounded-md border border-white/10 bg-white/5 px-2 py-0.5 font-mono text-[11px] font-medium text-indigo-200">{id}</span>
                    ))}
                  </div>
                )}
                <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-slate-300">{data.draft.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
              </>
            ) : <span className="text-sm text-slate-500">-</span>}
          </Card>

          <Card title="Evaluator Audit">
            {data.verdict ? (
              <>
                <div className="flex items-center justify-between">
                  <Badge text={data.verdict.verdict} />
                  <span className="font-mono text-sm font-bold text-white tabular-nums">{scorePct}%</span>
                </div>
                <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-white/10">
                  <div className={`h-2 rounded-full transition-all duration-500 ${data.verdict.verdict === "pass" ? "bg-gradient-to-r from-emerald-400 to-teal-400" : "bg-rose-500"}`} style={{ width: `${scorePct}%` }} />
                </div>
                {data.verdict.issues.length > 0 && (
                  <ul className="mt-3 space-y-1">
                    {data.verdict.issues.map((i, k) => <li key={k} className="text-xs text-rose-300">{i.severity}: {i.message}</li>)}
                  </ul>
                )}
              </>
            ) : <span className="text-sm text-slate-500">-</span>}
          </Card>

          <Card title="DB & RAG Evidence">
            <ul className="divide-y divide-white/5 text-xs">
              {data.evidence.facts.slice(0, 8).map((f, i) => (
                <li key={i} className="flex items-start justify-between gap-2 py-2 first:pt-0 last:pb-0">
                  <span className="text-slate-300">{f.fact}</span>
                  <span className="shrink-0 rounded bg-white/10 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">{f.source}</span>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
    </div>
  );
}

// ---------- Approvals ----------
function Approvals({ onOpen }: { onOpen: (id: string) => void }) {
  const { data, error, reload } = usePoll(() => api.approvals("pending"), 3000);
  const [reviewer, setReviewer] = useState("priya");
  const [role, setRole] = useState<"reviewer" | "senior">("reviewer");
  const [msg, setMsg] = useState<string | null>(null);

  const decide = async (a: Approval, d: "approved" | "rejected") => {
    setMsg(null);
    try { const r = await api.decide(a.approval_id, d, reviewer, role); setMsg(`${a.approval_id}: ${d} → run is now ${r.status}`); await reload(); }
    catch (e) { setMsg(`Refused: ${(e as Error).message}`); }
  };

  return (
    <div className="space-y-4">
      <Card title="Reviewer Session">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="text-slate-300">Name <input className="ml-1.5 rounded-xl border border-white/10 bg-slate-950/60 px-3 py-1.5 text-white" value={reviewer} onChange={(e) => setReviewer(e.target.value)} /></label>
          <label className="text-slate-300">Role
            <select className="ml-1.5 rounded-xl border border-white/10 bg-slate-950/60 px-3 py-1.5 text-white" value={role} onChange={(e) => setRole(e.target.value as "reviewer" | "senior")}>
              <option value="reviewer">reviewer (limit ₹500)</option>
              <option value="senior">senior (any amount)</option>
            </select>
          </label>
          {msg && <span className={`font-medium ${msg.startsWith("Refused") ? "text-rose-400" : "text-emerald-400"}`}>{msg}</span>}
        </div>
      </Card>
      {error && <p className="text-rose-400">{error}</p>}
      {(data ?? []).map((a) => (
        <Card key={a.approval_id}>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="max-w-2xl space-y-1.5">
              <p className="text-base font-bold text-white">
                {a.proposed_action.customer_id}: {a.proposed_action.kind.replace(/_/g, " ")} ₹{a.proposed_action.amount_inr}
                {a.proposed_action.senior_required && <span className="ml-2"><Badge text="handed_to_human" /></span>}
              </p>
              <p className="text-xs text-slate-400">Rules: {a.proposed_action.cited_rule_ids.join(", ")} · Evaluator score: {a.proposed_action.evaluator_score}</p>
              <p className="rounded-xl border border-white/10 bg-slate-950/60 p-3 text-sm text-slate-200">{a.proposed_action.customer_reply}</p>
            </div>
            <div className="flex flex-col gap-2">
              <button onClick={() => decide(a, "approved")} className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-emerald-500">Approve &amp; Execute</button>
              <button onClick={() => decide(a, "rejected")} className="rounded-xl bg-rose-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-rose-500">Reject</button>
              <button onClick={() => onOpen(a.run_id)} className="text-xs text-indigo-300 hover:underline">View Agent Trace</button>
            </div>
          </div>
        </Card>
      ))}
      {data && data.length === 0 && <Card><p className="py-6 text-center text-slate-400">Nothing waiting for approval.</p></Card>}
    </div>
  );
}

// ---------- Analytics ----------
const Stat = ({ label, value }: { label: string; value: string | number }) => (
  <Card><p className="text-[11px] uppercase tracking-wider text-slate-400">{label}</p><p className="mt-1 text-3xl font-bold text-white tabular-nums">{value}</p></Card>
);

function Bars({ title, data }: { title: string; data: Record<string, number> }) {
  const max = Math.max(1, ...Object.values(data));
  return (
    <Card title={title}>
      {Object.entries(data).map(([k, v]) => (
        <div key={k} className="mb-2 flex items-center gap-2 text-sm">
          <span className="w-36 truncate text-slate-300">{k.replace(/_/g, " ")}</span>
          <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-white/10">
            <div className="h-2.5 rounded-full bg-gradient-to-r from-indigo-500 to-fuchsia-500 transition-all duration-500" style={{ width: `${(v / max) * 100}%` }} />
          </div>
          <span className="w-6 text-right font-mono text-xs text-slate-300 tabular-nums">{v}</span>
        </div>
      ))}
    </Card>
  );
}

function AnalyticsPage() {
  const { data, error } = usePoll<Analytics>(api.analytics, 5000);
  if (error) return <p className="text-rose-400">{error}</p>;
  if (!data) return <Card><div className="shimmer-bar h-24 rounded-xl" /></Card>;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Total Runs" value={data.runs} />
        <Stat label="Auto-resolved" value={`${Math.round(data.auto_resolve_rate * 100)}%`} />
        <Stat label="Human Hand-off" value={`${Math.round(data.human_handoff_rate * 100)}%`} />
        <Stat label="Pending Approvals" value={data.pending_approvals} />
        <Stat label="Avg Evaluator Score" value={data.avg_evaluator_score ?? "-"} />
        <Stat label="Avg Loops" value={data.avg_loops} />
        <Stat label="Avg Agent Time" value={`${data.avg_agent_ms} ms`} />
      </div>
      <div className="grid gap-4 md:grid-cols-3"><Bars title="Intent Mix" data={data.by_intent} /><Bars title="Decisions" data={data.by_decision} /><Bars title="Status" data={data.by_status} /></div>
    </div>
  );
}

// ---------- Shell ----------
export default function App() {
  const [tab, setTab] = useState<Tab>("inbox");
  const [runId, setRunId] = useState<string | null>(null);
  const open = (id: string) => { setRunId(id); setTab("detail"); };
  const tabs: [Tab, string][] = [["inbox", "Inbox"], ["detail", "Ticket Detail"], ["approvals", "Approvals"], ["analytics", "Analytics"]];

  return (
    <div className="mx-auto max-w-7xl px-4 py-6">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-white/10 bg-white/[0.03] px-5 py-3.5 backdrop-blur-xl">
        <div className="flex items-center gap-3">
          <span className="h-2.5 w-2.5 rounded-full bg-emerald-400 shadow-lg shadow-emerald-400/50 animate-pulse" />
          <h1 className="bg-gradient-to-r from-indigo-300 via-violet-200 to-fuchsia-300 bg-clip-text text-xl font-extrabold tracking-tight text-transparent">
            VoxNerve
          </h1>
          <span className="hidden text-xs font-medium uppercase tracking-widest text-slate-400 sm:inline">Autonomous Customer Care</span>
        </div>
        <nav className="flex gap-1.5 rounded-xl bg-slate-950/50 p-1">
          {tabs.map(([t, label]) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-all ${
                tab === t ? "bg-indigo-600 text-white shadow-md shadow-indigo-500/30" : "text-slate-400 hover:bg-white/5 hover:text-slate-200"
              }`}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>
      {tab === "inbox" && <Inbox onOpen={open} />}
      {tab === "detail" && <Detail runId={runId} />}
      {tab === "approvals" && <Approvals onOpen={open} />}
      {tab === "analytics" && <AnalyticsPage />}
    </div>
  );
}
