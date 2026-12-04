# Decision Log (Architecture Decision Records)

Format: context → decision → consequences. Status: Accepted unless noted.

### ADR-001 Modular monolith
**Context:** 23 planned domains, small team, strong cross-domain transactions (a change order touches
contract, budget and forecast). **Decision:** one FastAPI deployable with domain packages and service
boundaries; no microservices. **Consequences:** simple deployment and transactions; boundaries are enforced
by convention and review; extraction remains possible later.

### ADR-002 PostgreSQL Row-Level Security as a second isolation layer
**Context:** a single missed `WHERE tenant_id = …` would leak data between competitors. **Decision:** every
tenant table has RLS keyed on transaction-local settings; the API connects as `qs_app` (not owner, no
BYPASSRLS); migrations run as `qs_owner`. Composite `(tenant_id, id)` FKs prevent cross-tenant references,
because FK checks bypass RLS. **Consequences:** defence in depth proven by SQL-level tests; pre-auth lookups
need narrowly scoped `SECURITY DEFINER` functions; RETURNING clauses must satisfy SELECT policies (context is
set before inserts).

### ADR-003 Transaction-local RLS context re-applied per transaction
**Context:** `set_config(..., is_local)` is safe with connection pooling but disappears on commit; reloading
attributes after commit then returned zero rows. **Decision:** the session stores its context in
`session.info` and an `after_begin` listener re-applies it to each new transaction. **Consequences:** no
context leakage across pooled connections, no manual restore calls; sessions are strictly request-scoped.

### ADR-004 Services flush, handlers commit
**Decision:** one unit of work per request; services call `flush()` only; route handlers commit once.
Failed-login audit events are committed explicitly before raising. **Consequences:** atomic multi-step
operations (e.g. project + creator membership + audit event).

### ADR-005 Synchronous SQLAlchemy with FastAPI
**Context:** async SQLAlchemy adds complexity (lazy loading pitfalls, greenlets) with little benefit for a
DB-bound CRUD API. **Decision:** sync sessions; FastAPI runs sync endpoints in a thread pool. Long-running
work goes to background workers. **Consequences:** simpler code; scale horizontally with more workers.

### ADR-006 Money representation
**Decision:** `Decimal` in Python, `NUMERIC(19,2)` for currency amounts, `NUMERIC(19,6)` unit rates,
`NUMERIC(19,4)` quantities, `NUMERIC(5,2)` percentages; ROUND_HALF_UP applied once at defined points; amounts
travel as JSON strings; floats rejected at the API boundary; inputs with more than 2 decimals rejected rather
than silently rounded; different currencies never summed. The UI never parses money into JS numbers.
**Alternative considered:** integer minor units — rejected because unit rates and quantities need more
precision than cents and NUMERIC keeps SQL aggregation exact. **Consequences:** exactness proven by tests.

### ADR-007 Cookie sessions with CSRF for the browser; Bearer for API clients
**Decision:** short-lived access JWT (15 min) + opaque rotating refresh token in HttpOnly cookies on the same
origin (Next.js proxies `/api/v1`), double-submit CSRF token; Bearer header supported for integrations.
**Consequences:** tokens are not readable by JavaScript (XSS impact reduced); refresh reuse detection gives
theft signal. JWT revocation is bounded by the 15 min TTL.

### ADR-008 Migrate entities in the phase that builds them
**Context:** the brief lists ~50 core entities. **Decision:** Phase 1 migrates only entities with services,
APIs, UI and tests; others are designed in DATABASE_SCHEMA.md and migrated with their module.
**Consequences:** no orphan tables or placeholder features; schema evolves through reviewed migrations.

### ADR-009 Classification datasets are customer-licensed
**Context:** CSI MasterFormat/UniFormat and OmniClass content is copyrighted/licensed. **Decision:** do not
ship their titles or numbering as seed data; provide import tooling and per-tenant classification systems.
Same for AIA/ConsensusDocs forms: model the data (G702/G703-compatible), not the form artwork.

### ADR-010 Next.js 15.5 (not 16) and TypeScript 5.9 (not 7)
**Context:** Next 16 and TypeScript 7 (native compiler) are recent major releases. **Decision:** use the
supported Next 15.5 line and TypeScript 5.9 for ecosystem stability; revisit at the start of Phase 3.

### ADR-011 No ESLint for now; strict TypeScript instead
**Context:** ESLint 9 is out of support and `next lint` is deprecated in Next 15.5. **Decision:** rely on
`tsc --strict` with `noUncheckedIndexedAccess` plus tests; add a supported linter (ESLint 10 flat config or
Biome) in Phase 2 (backlog item).

### ADR-012 Dependency pinning and upgrade policy
Exact pins for Python and npm (lockfile committed). Monthly dependency review; security patches within 7
days (critical) / 30 days (high); major upgrades via dedicated PRs with full test runs.

### ADR-013 Invitation links shown to the inviter (no email yet)
**Context:** no email provider is configured. **Decision:** the one-time link is shown once to the inviter
with an explicit notice; tokens are hashed at rest, single-use, 7-day expiry, bound to the invited email.
**Consequences:** email ownership is not verified in Phase 1 (risk R-6); add transactional email + email
verification in Phase 2.

### ADR-014 Project visibility through team membership
**Decision:** `projects.view_all` grants portfolio-wide visibility; otherwise users see projects whose team
includes them. Project creators are added to the team automatically. Out-of-scope records return 404.

### ADR-015 Truthful file scan status
**Decision:** with no malware scanner integrated, versions are stored as `not_scanned` and the UI states it;
uploads are still constrained by allow-lists and magic-byte checks.

### ADR-017 Two markets: United States and United Kingdom
**Context:** product owner decision (2026-11-18). **Decision:** organizations have a `country_code`
(`US` | `GB`) that sets currency (USD/GBP), measurement system (US customary/metric, changeable), time zone,
date format (MM/DD/YYYY vs DD/MM/YYYY), terminology (retainage vs retention) and address rules (state + ZIP
vs county + postcode). Addresses default to the organization's country but may be explicitly the other
country. US-only concepts (states, Davis-Bacon prevailing wage) are hidden for UK organizations.
UK-specific commercial standards (NRM, JCT/NEC, VAT, CIS) are scheduled into Phase 2+ (OD-12).

### ADR-018 Regional data residency by deployment
**Decision:** each region runs a separate stack (database, storage, secrets): US in AWS us-east-2, UK in
AWS eu-west-2 (London) for UK GDPR alignment. Organizations record `data_region` at creation (the
deployment's `QS_DEPLOYMENT_REGION`) and a deployment refuses to serve another region's organization
(`403 tenant_wrong_region`). Users sign up on their region's site. **Consequences:** no cross-region data
flows; a user working for organizations in both regions has one account per region. A global "region
picker" landing page is a later convenience.

### ADR-019 Transactional email via SMTP, sender clearviewqs@gmail.com
**Decision:** email is sent through a backend abstraction (`console` in development, `memory` in tests,
`smtp` in staging/production — enforced at startup). Initial sender: clearviewqs@gmail.com over Gmail SMTP
(STARTTLS, App Password held in the secret manager). Emails are sent after commit; failures are logged and
surfaced (e.g. `email_sent: false`) without rolling back the action. Used for invitations, password reset
and password-changed notices. **Consequences:** consumer Gmail has a ~500 recipients/day limit and weaker
deliverability; move to a custom domain (Workspace or SES with SPF/DKIM/DMARC) before onboarding customers
(OD-11). Supersedes the "link shown only to the inviter" approach of ADR-013 (the link remains as fallback).

### ADR-020 Two-factor authentication is optional
**Decision (product owner):** MFA is not mandatory and the app does not prompt users to enable it. TOTP MFA
remains available in Profile & security for users who want it. **Consequences:** account security relies on
strong passwords, rate limiting, refresh-token reuse detection and email-based recovery; per-organization
enforcement can be added later without schema changes if customers require it.

### ADR-021 Estimating calculation rules
**Decision:** a pure, unit-tested engine (`app/domains/estimating/calc.py`). Unit components are rounded to
6 dp; each component is extended (quantity × unit rate) and rounded **once** to cents/pence (ROUND_HALF_UP); the
line total is the sum of the rounded components, so every displayed build-up adds up exactly. Markups apply in
sequence on either the direct cost or the running total. Alternates are priced and reported but never added to
the total; excluded lines are informational. The UI shows previews from a stateless server endpoint
(`POST /estimating/calculate-line`) rather than calculating in the browser.

### ADR-022 Estimate versions and budget creation
**Decision:** versions move draft → issued → approved. Issuing snapshots totals; issued and approved versions are
frozen by database triggers. Only one draft exists at a time; a new version copies the latest. The original
budget is created from an **approved** version: one line per cost code (base scope), an "Unassigned" line for
uncoded items, and a line per markup flagged "in budget" (profit/fee normally are not). At most one approved
original budget per project (partial unique index); approved budgets are frozen by trigger and change later only
through transfers and change orders.

### ADR-023 UK commercial vocabulary and NRM
**Decision (product owner: "yes" to NRM structure and JCT/NEC from the start):** UK organizations get UK
procurement routes, JCT (SBC, DB, IC, ICD, MW, MP, MC) and NEC4 (ECC options A–F, ECSC) contract types and UK
roles, validated per country. NRM1/NRM2 are RICS publications: we ship **level-name templates only**
("Group element › Element › Sub-element › Component", "Work section › Item"); customers import their own
licensed codes. Same approach for US MasterFormat/UniFormat (ADR-009).

### ADR-024 Contracts and commitments share one lifecycle
**Decision:** prime contracts (with the client/employer) and commitments (subcontracts and purchase orders) use one
service and one lifecycle: draft → executed → closed, or draft → void. Executing records the original sum (sum of
lines) and the signed date; database triggers then freeze the commercial terms and lines, allowing only
executed → closed. Changes to the sum after execution will come through change orders (next milestone), never by
editing the original. Numbers auto-assign as PC-/SC-/PO-nnn per project unless given.
**Contract forms** are country-specific references (JCT, NEC4 for UK; AIA A401, ConsensusDocs 750 for US); no
contract text is shipped. **Currency** is the project currency in this milestone; multi-currency commitments are
deferred. **Cost codes:** each record carries a cost code structure, defaulting to the approved budget's (then the
latest estimate's), so lines roll up against the budget consistently.

### ADR-025 Commercial summary definitions
budget = approved original budget lines; committed = lines of executed or closed commitments; pending = lines of
draft commitments; uncommitted = budget − committed (negative = over-committed, flagged); contract value = lines
of executed/closed prime contracts (revenue side, shown for reference). All amounts are in project currency;
anything in another currency is excluded with a warning rather than converted.

### ADR-026 Change orders revise figures by derivation, never by editing
**Decision:** one change-order record targets exactly one executed prime contract (client side: revenue, with an
optional per-line `budget_amount` cost adjustment) or one executed commitment (supply side: committed cost).
Lifecycle draft ⇄ submitted → approved | rejected; draft/submitted → withdrawn. Content is editable only in draft
(return-to-draft supports negotiation); decisions are final — enforced by database triggers. Signed contracts and
the approved original budget are never modified: revised contract sum, revised commitment value and revised budget
are always computed as original + approved changes, so every revised figure traces back to specific approvals.
Approval snapshots the approved amount. Terminology and numbering follow the contract: CO/SCO (US), VAR/SV (JCT and
other UK forms), CE/SCE (NEC4). Notified and response-due dates drive overdue flags (NEC time bars, US notice
clauses). Omissions are negative amounts or negative quantities; measured lines round half-up away from zero.

### ADR-027 Immutable cost ledger and approved monthly forecasts
**Ledger:** `cost_transactions` is append-only (database grants SELECT/INSERT only to the runtime role, plus a trigger
blocking UPDATE/DELETE for every role). Corrections are reversing entries that reference the original (one reversal
per entry, unique index); reversals of reversals are refused. CSV import from accounting exports is all-or-nothing,
rejects a file already imported (SHA-256), accepts US (MM/DD/YYYY), UK (DD/MM/YYYY per tenant country) and ISO
dates, currency symbols, thousands separators and accounting negatives "(123.45)", and links rows to commitments
by number. **Forecast definitions** (one per project per month): cost to date (CTD) = ledger total by cost code to
period end; revised budget (RB) = approved budget + approved budget adjustments; committed (CM) = executed
commitments + approved commitment changes. Cost to complete (CTC) per cost code by method — `greater_of` (default)
= max(RB−CTD, CM−CTD, 0); `budget_remaining`; `committed_remaining`; `manual` (with mandatory note). Forecast final
cost FFC = CTD + CTC; variance = RB − FFC; revenue = revised contract sum + optional adjustment (reason required);
gross profit = revenue − FFC; margin = GP ÷ revenue (2 dp, half-up); percent complete is cost-to-cost (CTD ÷ FFC).
Drafts recompute live; **approval snapshots every figure and database triggers freeze it**. The dashboard shows
only the latest approved forecast per live project, never drafts. Cash flow and outstanding payments remain
unavailable until payment applications exist.

### ADR-028 Payment applications and interim valuations
**Decision:** one engine serves US pay applications and UK interim valuations against an executed prime contract.
The schedule of values is built from the contract lines plus approved change orders (added automatically, also
when a change is approved while a draft is open: submission is refused until the user has seen the new line).
Columns follow the familiar G703 layout (scheduled value, previous work, this period, materials presently stored,
completed and stored, %, balance, retention) and the summary follows the G702 lines 1–9; **no AIA form or text is
reproduced**. Work can be claimed by amount or by percent complete to date; negative amounts correct earlier
over-claims; nothing can exceed its scheduled value (extra work needs a change). Retention is computed per line and
rounded once, so the lines add up to the total. **"Less previous certificates" uses the amounts actually
certified**, so any amount the certifier cut is re-claimed automatically and nothing is double counted.
Lifecycle draft ⇄ submitted → certified → paid; one open application per contract (partial unique index);
database triggers freeze the claim and its snapshot once submitted, the certificate once certified, and everything
once paid. A certified amount below the claim needs a reason; above it is refused. Short payments remain as
outstanding. **UK dates** default to due = valuation date + 7 days, final date for payment = due + contract payment
period (14 days if not stated), pay-less notice = 5 days before the final date (JCT default); all editable because
contracts differ. US due date = application date + payment terms (30 days if not stated).
**Over/under billing** = gross billed to date (latest submitted application per contract, before retention) minus
earned revenue from the latest *approved* forecast; shown only when both exist. Recording the certificate and payment
needs `payments.certify`, which project managers do not have by default.

### ADR-029 Exportable reports
**Decision:** a single report model (title, metadata, sections of typed columns, totals, notes) rendered three ways
on the server: **CSV** (plain decimal strings, ISO dates, UTF-8 with BOM so Excel opens it correctly), **XLSX**
(numeric cells with 2-dp number formats, frozen headers, regional date format; values only, no formulas) and **PDF**
(landscape Letter in the US / A4 in the UK, repeated table headers, page footer with organization, report and
timestamp). Builders read through the owning domain services, so permissions, project visibility and every
figure are identical to the screens; nothing is recalculated or converted to float in the export layer.
Text cells beginning with `= + - @`, tab or CR are prefixed with `'` (spreadsheet formula injection). Responses are
`Cache-Control: no-store`, and every export is written to the audit log (`report.exported`). Libraries:
openpyxl 3.1.5 and ReportLab 5.1.0 (pinned; 5.1.1/5.1.2 were under two weeks old and skipped). PDFs use the
built-in Helvetica font: characters outside Latin-1 (e.g. Chinese, Arabic) are not drawn yet — embedding a Unicode
font is on the backlog. Reports: cost report (+ latest approved forecast), cost ledger (date range), change order /
variation register, forecast, pay application / valuation (G702/G703-compatible layout, not an AIA document),
portfolio.

### ADR-030 Subcontractor / supplier applications post cost on certification
**Decision:** the payment application engine serves both directions. An application targets either the prime
contract (outgoing: we bill the client) or one executed subcontract / PO (incoming: they bill us); exactly one,
enforced by a CHECK. Incoming schedules of values come from commitment lines plus approved commitment changes (a
change's cost code is used when all its lines share one). **Certifying an incoming application posts its cost to
the ledger**: per cost code, the increase in completed-and-stored (gross, before retention, since retention withheld
is still owed) over the previous application. Posted entries are linked to the application and cannot be reversed
by hand; corrections go on the next application (negative amounts allowed). Because we are the certifier, incoming
applications are certified as assessed: to pay less, return to draft and adjust lines, so cost and retention stay
consistent. Client billing figures (billed to date, over/under billing) use outgoing applications only; payables
(owed to subcontractors, retention held from them) use incoming only. **No double counting:** do not also import
the same subcontractor invoices from accounting; entries posted from applications are marked in the ledger.

### ADR-031 Retention release by rate, with a reason, driven by completion dates
**Decision:** retention is released the way G702/JCT practice does it — a later application carries a lower
retention rate (half at practical/substantial completion, nil at the end of the defects/warranty period), and the
difference flows through "total earned less retention" into the amount due. No separate release documents and no
manual cash entries, so the arithmetic stays the single engine already tested. Rules: the rate can never exceed the
contract rate; any rate different from the previous application's (or the contract's on the first) needs a reason,
which is frozen with the claim. Practical/substantial completion and the defects/warranty end date are recorded on
executed contracts and commitments outside the frozen terms (they are events after signing; `contracts.execute` /
`commitments.execute` permission); the end date defaults to completion + the contract's defects period. Starting
an application with "release half" or "release the remainder" requires those dates. The **retention register**
shows, per contract and subcontract, the rate now, retention held, retention released (= full-rate retention on the
same work − held, exact) and the next release step with its due date and an overdue flag.

### ADR-032 Cash flow from recorded money, certificates due and an explicit plan
**Decision:** project cash flow is built monthly from three clearly separated sources. **Actual:** client payments
received and payments made on subcontractor applications (by paid date), plus other actual ledger costs by ledger
date (accruals are not cash; costs posted from applications are excluded so nothing is counted twice).
**Scheduled:** certified-but-unpaid applications in the month of their final date for payment (or due date);
overdue amounts sit in the current month and are flagged. **Planned:** the user's own plan for the current and
future months (editable, audited, never derived silently). Past months show actuals only. A "spread remaining" helper
fills the plan from next month to planned completion with what the latest **approved** forecast still expects
(revenue − received − certified; final cost − paid − certified), split evenly and exact to the cent (each month
rounded down, the last month takes the remainder). The dashboard reports cash to date and the next 90 days per
currency; with this, no dashboard metric is marked unavailable. Limitation: costs imported from accounting are
treated as paid on their ledger date; true payment dates for non-subcontract costs need an accounting integration.

### ADR-033 Production hardening before go-live
**Decision:** (1) the API validates its whole production configuration at start-up and refuses to run with any
unsafe setting, reporting all problems together; (2) readiness (`/health/ready`) checks the database, the schema's
migration version against the newest migration shipped in the build, and Redis, and returns 503 otherwise — the
runtime role was granted read access to `alembic_version` only (rev. 0011); (3) a browser Content-Security-Policy
and related headers on every page; (4) checksummed logical backups and a restore script that refuses non-empty
targets and tampered files, verified end to end; (5) a CI dependency-audit gate. **Backups never leave their
jurisdiction** — this corrects the earlier "cross-region snapshot copy" plan, which would have moved UK data out
of the UK on providers with a single UK region (AWS, Google Cloud); Azure offers two UK regions. Recorded as an
open decision for the choice of cloud.

### ADR-034 Google Cloud deployment (digitalqs.com)
**Decision:** each region is an independent Terraform-defined stack on Google Cloud — Cloud Run (API, web,
migration job), Cloud SQL PostgreSQL 16 with PITR and 35 days of backups stored in the same region, Memorystore
Redis (AUTH, private VPC), a private versioned Cloud Storage bucket used through its S3-compatible API (HMAC key in
Secret Manager; the client omits AWS-only headers and SDK checksum headers), Secret Manager with in-region
replicas only, and a global HTTPS load balancer per host routing `/api/*` to the API and the rest to the web app
(so everything is same-origin). US: us-central1; UK: europe-west2 (London) — UK data and backups never leave
London. **The runtime database role is created by the app's bootstrap job, never through the cloud API/console**, so
it can never hold BYPASSRLS; the job refuses a pre-existing role it did not create, and readiness fails if the
runtime role could bypass RLS. The API receives only the runtime database URL; the owner URL goes only to the
migration job. Releases run from a manual GitHub workflow with keyless Workload Identity Federation limited to this
repository and a deploy identity that can only push images and roll out Cloud Run; production environments require
the owner's approval. Infrastructure changes are applied by the owner from Cloud Shell. Terraform is validated in
CI; it could not be executed where it was written.

### ADR-016 Dashboard never estimates unavailable metrics
**Decision:** commercial metrics needing Phase 2 data are listed as unavailable with the reason, instead of
being approximated from contract values.
