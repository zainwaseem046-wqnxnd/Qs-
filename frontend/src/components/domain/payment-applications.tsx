"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Wallet } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Alert, EmptyState, ErrorState, Spinner } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/form";
import { Stat } from "@/components/ui/page";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";
import { formatDate, P } from "@/lib/hooks";
import { formatMoney, formatPercent } from "@/lib/money";
import { terms } from "@/lib/region";
import type { BillingSummary, ContractListItem, PaymentApplicationDetail, PaymentApplicationSummary, Project, RetentionRow } from "@/lib/types";

export const PAY_TONES = { draft: "neutral", submitted: "accent", certified: "warning", paid: "success" } as const;
export const PAY_STATUS: Record<string, string> = { draft: "Draft", submitted: "Submitted", certified: "Certified", paid: "Paid" };
const msg = (err: unknown) => (err instanceof ApiError ? err.message : "Something went wrong");
const today = () => new Date().toISOString().slice(0, 10);

export function PayStatus({ a }: { a: Pick<PaymentApplicationSummary, "status" | "is_overdue"> }) {
  return (
    <span className="inline-flex flex-wrap gap-1">
      <Badge tone={PAY_TONES[a.status]}>{PAY_STATUS[a.status]}</Badge>
      {a.is_overdue && <Badge tone="danger">Payment overdue</Badge>}
    </span>
  );
}

export function BillingSummaryCards({ project }: { project: Project }) {
  const q = useQuery({ queryKey: ["billing-summary", project.id], queryFn: () => api<BillingSummary>(`/projects/${project.id}/billing-summary`) });
  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorState error={q.error} />;
  const b = q.data;
  const c = b.currency;
  const position = b.over_billed === null
    ? { value: "—", sub: b.billed_to_date === null ? "No submitted applications yet" : "Needs an approved forecast to measure earned revenue" }
    : b.over_billed !== "0.00"
      ? { value: <span className="text-warning">{formatMoney(b.over_billed, c)} over</span>, sub: `Billed ${formatMoney(b.billed_to_date, c)} vs earned ${formatMoney(b.earned_revenue, c)}` }
      : { value: <span className={cn(b.under_billed !== "0.00" && "text-accent")}>{formatMoney(b.under_billed, c)} under</span>, sub: `Billed ${formatMoney(b.billed_to_date, c)} vs earned ${formatMoney(b.earned_revenue, c)}` };
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Stat label="Certified to date" value={formatMoney(b.certified_to_date, c)} sub={`Paid ${formatMoney(b.paid_to_date, c)}`} />
      <Stat label="Outstanding" value={<span className={cn(b.overdue_count > 0 && "text-danger")}>{formatMoney(b.outstanding, c)}</span>} sub={`${b.overdue_count ? `${b.overdue_count} overdue · ` : ""}Awaiting certification ${formatMoney(b.awaiting_certification, c)}`} />
      <Stat label={`${terms().retainage} held`} value={formatMoney(b.retention_held, c)} sub="On the latest application of each contract" />
      <Stat label="Billing position" value={position.value} sub={b.forecast_period && b.over_billed !== null ? `${position.sub} (forecast ${formatDate(b.forecast_period)})` : position.sub} />
      <Stat label="Certified to subcontractors" value={formatMoney(b.subcontract.certified_to_date, c)} sub={`Paid ${formatMoney(b.subcontract.paid_to_date, c)}`} />
      <Stat label="Owed to subcontractors" value={<span className={cn(b.subcontract.overdue_count > 0 && "text-danger")}>{formatMoney(b.subcontract.outstanding, c)}</span>} sub={`${b.subcontract.overdue_count ? `${b.subcontract.overdue_count} overdue · ` : ""}Awaiting your certification ${formatMoney(b.subcontract.awaiting_certification, c)}`} />
      <Stat label={`${terms().retainage} held from subcontractors`} value={formatMoney(b.subcontract.retention_held, c)} sub="On the latest application of each subcontract" />
    </div>
  );
}

type Direction = "outgoing" | "incoming";
interface ListScope { projectId: string; archived: boolean; direction: Direction; commitment?: { id: string; label: string } }

function NewApplicationDialog({ scope, open, onClose }: { scope: ListScope; open: boolean; onClose: () => void }) {
  const router = useRouter();
  const qc = useQueryClient();
  const { notify } = useToast();
  const incoming = scope.direction === "incoming";
  const kind = incoming ? "commitments" : "contracts";
  const targets = useQuery({ queryKey: [kind, scope.projectId], queryFn: () => api<ContractListItem[]>(`/${kind}`, { query: { project_id: scope.projectId } }), enabled: open && !scope.commitment });
  const executed = scope.commitment ? [{ id: scope.commitment.id, number: scope.commitment.label, title: "", counterparty: null }] : (targets.data ?? []).filter((c) => c.status === "executed");
  const [targetId, setTargetId] = useState("");
  const [periodTo, setPeriodTo] = useState(today());
  const [appDate, setAppDate] = useState(today());
  const [release, setRelease] = useState("none");
  const [error, setError] = useState<string | null>(null);
  const chosen = targetId || executed[0]?.id;
  const create = useMutation({
    mutationFn: () => api<PaymentApplicationDetail>(`/projects/${scope.projectId}/payment-applications`, { method: "POST", body: { [incoming ? "commitment_id" : "contract_id"]: chosen, period_to: periodTo, application_date: appDate, retention_release: release } }),
    onSuccess: (a) => {
      void qc.invalidateQueries({ queryKey: ["payment-applications", scope.projectId] });
      notify(`${a.label} started`);
      onClose();
      router.push(`/payment-applications/${a.id}`);
    },
    onError: (err) => setError(msg(err)),
  });
  const t = terms();
  const uk = t.payApp === "Valuation";
  const title = incoming ? `Record a subcontractor ${uk ? "valuation" : "application"}` : `New ${t.payApp.toLowerCase()}`;
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()} title={title}
      description={incoming ? "Enter what the subcontractor or supplier has applied for against their signed subcontract or order. Certifying it posts the cost to the ledger." : "The schedule of values is taken from the signed contract and its approved changes. Previous figures carry forward."}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={create.isPending} disabled={!executed.length}
        onClick={() => { setError(null); if (!periodTo) return setError("Enter the period end date"); create.mutate(); }}>Start draft</Button></>}>
      <div className="space-y-4">
        {error && <Alert tone="danger">{error}</Alert>}
        {targets.isLoading ? <Spinner /> : !executed.length ? (
          <Alert tone="warning">{incoming ? "There is no signed (executed) subcontract or purchase order on this project yet." : "There is no signed (executed) prime contract on this project yet."}</Alert>
        ) : (
          <>
            {!scope.commitment && <Field label={incoming ? "Subcontract / purchase order" : "Contract"} required>{(p) => <Select {...p} value={chosen} onChange={(e) => setTargetId(e.target.value)}>{executed.map((c) => <option key={c.id} value={c.id}>{c.number} — {c.title}{c.counterparty ? ` (${c.counterparty})` : ""}</option>)}</Select>}</Field>}
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={uk ? "Valuation date" : "Period to"} required>{(p) => <Input {...p} type="date" value={periodTo} onChange={(e) => setPeriodTo(e.target.value)} />}</Field>
              <Field label={incoming ? "Date received" : "Application date"} required>{(p) => <Input {...p} type="date" value={appDate} max={today()} onChange={(e) => setAppDate(e.target.value)} />}</Field>
            </div>
            <Field label={t.retainage} hint="Releases need the completion dates recorded on the contract">{(p) => (
              <Select {...p} value={release} onChange={(e) => setRelease(e.target.value)}>
                <option value="none">Keep the current rate</option>
                <option value="half">Release half ({uk ? "practical" : "substantial"} completion)</option>
                <option value="full">Release the remainder (end of {uk ? "rectification" : "warranty"} period)</option>
              </Select>
            )}</Field>
          </>
        )}
      </div>
    </Dialog>
  );
}

export function PaymentApplicationsList({ scope, title, description }: { scope: ListScope; title: string; description: string }) {
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const query = { direction: scope.direction, commitment_id: scope.commitment?.id };
  const q = useQuery({ queryKey: ["payment-applications", scope.projectId, query], queryFn: () => api<PaymentApplicationSummary[]>(`/projects/${scope.projectId}/payment-applications`, { query }) });
  const t = terms();
  const incoming = scope.direction === "incoming";
  const canCreate = can(P.PAYMENTS_EDIT) && !scope.archived;
  const newLabel = incoming ? "Record application" : `New ${t.payApp.toLowerCase()}`;
  return (
    <Card>
      <CardHeader title={title} description={description}
        actions={canCreate ? <Button onClick={() => setOpen(true)}><Plus className="size-4" />{newLabel}</Button> : undefined} />
      {q.isLoading ? <Spinner /> : q.error ? <ErrorState error={q.error} /> : !q.data?.length ? (
        <EmptyState icon={<Wallet className="size-6" />} title="Nothing here yet" description={incoming
          ? "When a subcontractor or supplier applies for payment, record it here, assess it line by line and certify it. The certified value is posted to the cost ledger."
          : "Start one against a signed prime contract. Claim work by amount or percent complete, then submit, record the certificate and the payment."} />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{title}</caption>
            <thead><tr className="border-b border-border bg-surface-2/60 text-left text-xs font-semibold uppercase tracking-wide text-subtle">
              <th className="px-4 py-2.5">Application</th><th className="px-4 py-2.5">Status</th><th className="px-4 py-2.5">Period to</th><th className="px-4 py-2.5 text-right">Applied for</th><th className="px-4 py-2.5 text-right">Certified</th><th className="px-4 py-2.5 text-right">Paid</th><th className="px-4 py-2.5 text-right">Outstanding</th><th className="px-4 py-2.5">Due</th>
            </tr></thead>
            <tbody className="num">
              {q.data.map((a) => (
                <tr key={a.id} className="border-b border-border hover:bg-surface-2/70">
                  <td className="px-4 py-2.5 font-sans"><Link className="font-medium text-accent hover:underline" href={`/payment-applications/${a.id}`}>{a.label}</Link><span className="block text-xs text-subtle">{incoming ? `${a.counterparty ?? ""} · ${a.contract_title}` : `${a.contract_number} ${a.contract_title}`}</span></td>
                  <td className="px-4 py-2.5 font-sans"><PayStatus a={a} /></td>
                  <td className="px-4 py-2.5">{formatDate(a.period_to)}</td>
                  <td className="px-4 py-2.5 text-right">{a.amount_due ? formatMoney(a.amount_due, a.currency) : <span className="text-subtle">Draft</span>}</td>
                  <td className="px-4 py-2.5 text-right">{a.certified_amount ? formatMoney(a.certified_amount, a.currency) : "—"}</td>
                  <td className="px-4 py-2.5 text-right">{a.paid_amount ? formatMoney(a.paid_amount, a.currency) : "—"}</td>
                  <td className={cn("px-4 py-2.5 text-right", a.is_overdue && "text-danger")}>{a.outstanding !== "0.00" ? formatMoney(a.outstanding, a.currency) : "—"}</td>
                  <td className="px-4 py-2.5">{formatDate(a.final_payment_date ?? a.due_date)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <NewApplicationDialog scope={scope} open={open} onClose={() => setOpen(false)} />
    </Card>
  );
}

export function RetentionRegister({ project }: { project: Project }) {
  const q = useQuery({ queryKey: ["retention", project.id], queryFn: () => api<RetentionRow[]>(`/projects/${project.id}/retention`) });
  const t = terms();
  const c = project.currency;
  if (q.isLoading || !q.data?.length) return null;
  return (
    <Card>
      <CardHeader title={`${t.retainage} register`} description={`Held now, released so far (against the full contract rate on the same work) and the next release. Record completion dates on each contract to schedule releases.`} />
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">{t.retainage} register</caption>
          <thead><tr className="border-b border-border bg-surface-2/60 text-left text-xs font-semibold uppercase tracking-wide text-subtle">
            <th className="px-4 py-2.5">Contract</th><th className="px-4 py-2.5">Side</th><th className="px-4 py-2.5 text-right">Rate</th><th className="px-4 py-2.5 text-right">Held</th><th className="px-4 py-2.5 text-right">Released</th><th className="px-4 py-2.5">Next release</th>
          </tr></thead>
          <tbody className="num">
            {q.data.map((r) => (
              <tr key={r.target_id} className="border-b border-border">
                <td className="px-4 py-2.5 font-sans"><Link className="font-medium text-accent hover:underline" href={`/${r.direction === "incoming" ? "commitments" : "contracts"}/${r.target_id}`}>{r.number}</Link><span className="block text-xs text-subtle">{r.counterparty ?? r.title}</span></td>
                <td className="px-4 py-2.5 font-sans text-xs">{r.direction === "incoming" ? "We hold (subcontractor)" : "Client holds"}</td>
                <td className="px-4 py-2.5 text-right">{formatPercent(r.current_rate)}{r.current_rate !== r.contract_rate && <span className="block text-xs text-subtle">of {formatPercent(r.contract_rate)}</span>}</td>
                <td className="px-4 py-2.5 text-right font-medium">{formatMoney(r.held, c)}</td>
                <td className="px-4 py-2.5 text-right">{formatMoney(r.released, c)}</td>
                <td className="px-4 py-2.5 font-sans">{r.next_release ? <span className={cn(r.release_overdue && "text-danger")}>{r.next_release} · {formatDate(r.next_release_due)}{r.release_overdue && <Badge tone="danger" className="ml-2">Due</Badge>}</span> : <span className="text-subtle">{r.held === "0.00" ? "Fully released" : "Completion not recorded"}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export function PaymentsPanel({ project }: { project: Project }) {
  const t = terms();
  const base = { projectId: project.id, archived: !!project.archived_at };
  return (
    <div className="space-y-6">
      <BillingSummaryCards project={project} />
      <PaymentApplicationsList scope={{ ...base, direction: "outgoing" }} title={`Client ${t.payApps.toLowerCase()}`} description="Applications to the client / employer for payment against the prime contract" />
      <RetentionRegister project={project} />
      <PaymentApplicationsList scope={{ ...base, direction: "incoming" }} title="Subcontractor and supplier applications" description="Applications you receive against subcontracts and purchase orders. Certifying one posts its cost to the ledger." />
    </div>
  );
}
