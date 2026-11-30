"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Banknote, Wand2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmButton, Dialog } from "@/components/ui/dialog";
import { Alert, EmptyState, ErrorState, Spinner } from "@/components/ui/feedback";
import { ExportMenu } from "@/components/ui/export-menu";
import { Field, Input } from "@/components/ui/form";
import { Stat } from "@/components/ui/page";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { addMoney, decimalError, toCents } from "@/lib/decimal";
import { formatMoney } from "@/lib/money";
import type { CashFlow, CashFlowMonth, Project } from "@/lib/types";

const msg = (err: unknown) => (err instanceof ApiError ? err.message : "Something went wrong");
const monthLabel = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: "short", year: "numeric" });
const strip = (v: string) => v.trim().replace(/,/g, "");
const neg = (v: string) => v.startsWith("-");
const zero = (v: string) => v === "0.00";

function PlanDialog({ project, month, onClose }: { project: Project; month: CashFlowMonth | null; onClose: () => void }) {
  const qc = useQueryClient();
  const { notify } = useToast();
  const [pin, setPin] = useState("");
  const [pout, setPout] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (month) { setPin(month.planned_in); setPout(month.planned_out); setNote(month.note ?? ""); setError(null); } }, [month]);
  const save = useMutation({
    mutationFn: () => api<CashFlow>(`/projects/${project.id}/cash-flow/plan/${month!.month}`, { method: "PUT", body: { planned_in: strip(pin), planned_out: strip(pout), note: note.trim() || null } }),
    onSuccess: (cf) => { qc.setQueryData(["cash-flow", project.id], cf); void qc.invalidateQueries({ queryKey: ["dashboard"] }); notify("Plan saved"); onClose(); },
    onError: (err) => setError(msg(err)),
  });
  const c = project.currency;
  return (
    <Dialog open={!!month} onOpenChange={(o) => !o && onClose()} title={month ? `Plan for ${monthLabel(month.month)}` : ""}
      description="Cash you expect to receive and pay this month, on top of certified amounts already falling due."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={save.isPending} onClick={() => {
        setError(null);
        const e = decimalError(pin, 2, { required: true, label: "Planned in" }) ?? decimalError(pout, 2, { required: true, label: "Planned out" });
        if (e) return setError(e);
        save.mutate();
      }}>Save</Button></>}>
      <div className="space-y-4">
        {error && <Alert tone="danger">{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={`Planned in (${c})`} required>{(p) => <Input {...p} value={pin} onChange={(e) => setPin(e.target.value)} inputMode="decimal" className="num" />}</Field>
          <Field label={`Planned out (${c})`} required>{(p) => <Input {...p} value={pout} onChange={(e) => setPout(e.target.value)} inputMode="decimal" className="num" />}</Field>
        </div>
        <Field label="Note">{(p) => <Input {...p} value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} placeholder="e.g. client paying early" />}</Field>
      </div>
    </Dialog>
  );
}

export function CashFlowPanel({ project }: { project: Project }) {
  const qc = useQueryClient();
  const { notify } = useToast();
  const [editing, setEditing] = useState<CashFlowMonth | null>(null);
  const q = useQuery({ queryKey: ["cash-flow", project.id], queryFn: () => api<CashFlow>(`/projects/${project.id}/cash-flow`) });
  const spread = useMutation({
    mutationFn: () => api<{ months: number; remaining_in: string; remaining_out: string }>(`/projects/${project.id}/cash-flow/spread`, { method: "POST" }),
    onSuccess: async (r) => { await qc.invalidateQueries({ queryKey: ["cash-flow", project.id] }); void qc.invalidateQueries({ queryKey: ["dashboard"] }); notify(`Plan spread over ${r.months} month${r.months === 1 ? "" : "s"}`); },
    onError: (err) => notify(msg(err), "danger"),
  });
  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorState error={q.error} />;
  const cf = q.data;
  const c = cf.currency;
  const toDate = cf.months.reduce((a, m) => a + (m.period === "future" ? 0 : 1), 0);
  const current = cf.months.find((m) => m.period === "current");
  const cumulativeNow = current?.cumulative ?? "0.00";
  const lowest = cf.months.reduce((lo, m) => (lo === null || toCents(m.cumulative) < toCents(lo.cumulative) ? m : lo), null as CashFlowMonth | null);
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Received to date" value={formatMoney(cf.totals.actual_in, c)} sub={`From the client over ${toDate} month${toDate === 1 ? "" : "s"}`} />
        <Stat label="Paid to date" value={formatMoney(addMoney(cf.totals.actual_out_subcontract, cf.totals.actual_out_other), c)} sub={`Subcontractors ${formatMoney(cf.totals.actual_out_subcontract, c)} · other ${formatMoney(cf.totals.actual_out_other, c)}`} />
        <Stat label="Cash position (incl. this month)" value={<span className={cn(neg(cumulativeNow) && "text-danger")}>{formatMoney(cumulativeNow, c)}</span>} sub={!zero(cf.overdue_in) ? `${formatMoney(cf.overdue_in, c)} overdue from the client` : "Cumulative net to the end of this month"} />
        <Stat label="Lowest point" value={lowest ? <span className={cn(neg(lowest.cumulative) && "text-danger")}>{formatMoney(lowest.cumulative, c)}</span> : "—"} sub={lowest ? `${monthLabel(lowest.month)} — plan funding if negative` : undefined} />
      </div>
      <Card>
        <CardHeader title="Cash flow by month" description="Past months show actual cash. This month and later add certified amounts falling due and your plan. Select a future month to edit its plan."
          actions={<div className="flex flex-wrap gap-2">
            <ExportMenu size="sm" path={`/projects/${project.id}/reports/cash-flow`} />
            {cf.can_edit && <ConfirmButton size="sm" buttonVariant="secondary" variant="primary" label={<><Wand2 className="size-4" />Spread remaining</>}
              title="Spread the remaining cash evenly?" description="Replaces the plan from next month to planned completion with an even spread of what remains in the latest approved forecast. You can edit any month afterwards."
              confirmLabel="Spread" onConfirm={() => spread.mutateAsync()} />}
          </div>} />
        {cf.months.length === 0 ? <EmptyState icon={<Banknote className="size-6" />} title="No cash yet" /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="sr-only">Cash flow by month</caption>
              <thead><tr className="border-b border-border bg-surface-2/60 text-left text-xs font-semibold uppercase tracking-wide text-subtle">
                <th className="px-4 py-2.5">Month</th><th className="px-4 py-2.5 text-right">Received</th><th className="px-4 py-2.5 text-right">Paid out</th><th className="px-4 py-2.5 text-right">Certified in</th><th className="px-4 py-2.5 text-right">Certified out</th><th className="px-4 py-2.5 text-right">Planned in</th><th className="px-4 py-2.5 text-right">Planned out</th><th className="px-4 py-2.5 text-right">Net</th><th className="px-4 py-2.5 text-right">Cumulative</th>
              </tr></thead>
              <tbody className="num">
                {cf.months.map((m) => {
                  const editable = cf.can_edit && m.period !== "past";
                  const paidOut = addMoney(m.actual_out_subcontract, m.actual_out_other);
                  return (
                    <tr key={m.month} className={cn("border-b border-border", m.period === "current" && "bg-accent-soft/40", editable && "cursor-pointer hover:bg-surface-2/70")}
                      onClick={editable ? () => setEditing(m) : undefined} tabIndex={editable ? 0 : undefined}
                      onKeyDown={editable ? (e) => { if (e.key === "Enter") setEditing(m); } : undefined}
                      aria-label={editable ? `Edit plan for ${monthLabel(m.month)}` : undefined}>
                      <td className="px-4 py-2.5 font-sans">{monthLabel(m.month)}{m.period === "current" && <Badge tone="accent" className="ml-2">This month</Badge>}{m.note && <span className="block text-xs text-subtle">{m.note}</span>}</td>
                      <td className="px-4 py-2.5 text-right">{zero(m.actual_in) ? "—" : formatMoney(m.actual_in, c)}</td>
                      <td className="px-4 py-2.5 text-right">{zero(paidOut) ? "—" : formatMoney(paidOut, c)}</td>
                      <td className="px-4 py-2.5 text-right">{zero(m.scheduled_in) ? "—" : formatMoney(m.scheduled_in, c)}</td>
                      <td className="px-4 py-2.5 text-right">{zero(m.scheduled_out) ? "—" : formatMoney(m.scheduled_out, c)}</td>
                      <td className="px-4 py-2.5 text-right">{zero(m.planned_in) ? "—" : formatMoney(m.planned_in, c)}</td>
                      <td className="px-4 py-2.5 text-right">{zero(m.planned_out) ? "—" : formatMoney(m.planned_out, c)}</td>
                      <td className={cn("px-4 py-2.5 text-right", neg(m.net) && "text-danger")}>{formatMoney(m.net, c)}</td>
                      <td className={cn("px-4 py-2.5 text-right font-medium", neg(m.cumulative) && "text-danger")}>{formatMoney(m.cumulative, c)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {!cf.planned_completion_date && <Alert tone="info">Set the project&apos;s planned completion date to extend the cash flow to completion and use &ldquo;Spread remaining&rdquo;.</Alert>}
      <p className="text-xs text-subtle">Paid out = payments recorded on subcontractor applications + other actual costs in the ledger by ledger date (accruals are not cash). Certified amounts appear in the month they fall due; anything already overdue is shown in this month.</p>
      <PlanDialog project={project} month={editing} onClose={() => setEditing(null)} />
    </div>
  );
}
