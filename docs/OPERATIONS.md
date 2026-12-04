# Operations Runbook

How QS Intelligence is deployed, checked, backed up and restored. Hosting: **Google Cloud**, domain
**digitalqs.com** — step-by-step setup in [DEPLOYMENT_GCP.md](DEPLOYMENT_GCP.md). Nothing has been deployed yet;
it needs the owner's actions listed there and explicit authorisation.

## 1. Topology (per region)

Each region (US, UK) is a separate, independent stack: web (Next.js), API (FastAPI), PostgreSQL 16 + pgvector,
Redis, object storage (S3-compatible). Organizations are served only by the region they signed up in
(`QS_DEPLOYMENT_REGION`, ADR-017). **Nothing — including backups — leaves its region's jurisdiction.**

## 2. Configuration and secrets

The API refuses to start in `staging` / `production` unless every item below is safe, and lists all problems at
once (`app/core/config.py`, tested in `tests/test_production_hardening.py`).

| Setting | Production requirement | Secret? |
|---|---|---|
| `QS_ENVIRONMENT` | `production` (or `staging`) | no |
| `QS_DEPLOYMENT_REGION` | `us` or `uk` | no |
| `QS_DATABASE_URL` | runtime role `qs_app` (RLS applies); never the owner; no dev password | **yes** |
| `QS_MIGRATION_DATABASE_URL` | schema owner `qs_owner`, used only by migrations | **yes** |
| `QS_REDIS_URL` | shared Redis (TLS `rediss://`), not localhost | **yes** if it holds a password |
| `QS_JWT_SECRET` | 32+ random characters | **yes** |
| `QS_FIELD_ENCRYPTION_KEY` | Fernet key (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) | **yes** |
| `QS_COOKIE_SECURE` | `true` | no |
| `QS_PUBLIC_APP_URL`, `QS_CORS_ORIGINS` | `https://…`, never localhost or `*` | no |
| `QS_STORAGE_BACKEND`, `QS_S3_BUCKET`, `QS_S3_REGION` | `s3`, a bucket in the same region | no |
| `QS_EMAIL_BACKEND`, `QS_SMTP_*` | `smtp`; `QS_SMTP_PASSWORD` = Gmail App Password for clearviewqs@gmail.com | **yes** (password) |
| `QS_EMAIL_FROM_ADDRESS` | a real sender, e.g. clearviewqs@gmail.com | no |
| `QS_RATE_LIMIT_ENABLED` | `true` | no |
| Web: `QS_API_ORIGIN`, `QS_HSTS=true`, `NEXT_OUTPUT=standalone` | API internal address; HSTS only over HTTPS | no |

Secrets live only in the cloud provider's secret manager and are injected at runtime. They are never committed,
never put in images, never pasted in chat.

## 3. Deploying a release

1. CI green on the commit: lint, type checks, unit/integration tests (incl. tenant isolation and SQL-level
   immutability), production build, end-to-end tests, **dependency audit** (`pip-audit`, `npm audit` — any known
   vulnerability fails the build).
2. Take a backup (§5) before any migration.
3. Run migrations with the owner URL: `alembic upgrade head`. Migrations are additive and reviewed; destructive
   downgrades are documented in the revision.
4. Roll out API then web. The load balancer only sends traffic to instances whose readiness check passes.
5. Smoke test: sign in, open the dashboard, open a project, download a report.

## 4. Health checks

| Endpoint | Use | Healthy |
|---|---|---|
| `GET /api/v1/health` | liveness (restart if failing) | 200 `{"status":"ok","database":"ok"}` |
| `GET /api/v1/health/ready` | readiness (route traffic only when passing) | 200 with `database`, `migration`, `redis` all `ok` |

Readiness returns **503** with the failing check, e.g. `"migration": "at 0010, expected 0011"` when a release
was deployed before its migration ran.

## 5. Backups and restore

* **Automated:** managed PostgreSQL point-in-time recovery (target RPO 15 min) and daily snapshots, retained
  35 days, copied only to storage **in the same jurisdiction** (US → another US region; UK → UK only, see §1).
  Object storage versioning on the documents bucket.
* **Logical backups** (portable, verifiable): `backend/scripts/backup.sh "$QS_BACKUP_DATABASE_URL" /backups`
  writes `qs-<UTC timestamp>.dump` (PostgreSQL custom format) and a `.sha256` checksum.
* **Restore:** create the target database and roles with `backend/scripts/bootstrap_db.sh <db>`, then
  `backend/scripts/restore.sh <dump> <owner-url-of-target>`. The script verifies the checksum, refuses a
  non-empty target, skips superuser-owned extension entries, and restores owners, grants, RLS policies and the
  immutability triggers. Then run `alembic upgrade head` and check readiness.
* **Verified:** a restore of the development database reproduced identical row counts on every checked table,
  all 47 RLS policies and 20 triggers; the runtime role saw no rows without a tenant context; the audit log stayed
  append-only; a second restore over the data and a tampered dump were both refused.
* **Drill:** restore the latest backup into a scratch database every quarter and record the time taken
  (target RTO 4 h).

## 6. Monitoring and alerts (to configure at deployment)

* Readiness failures, 5xx rate, p95 latency per endpoint, database CPU / storage / connections, Redis memory.
* Security signals: spikes in `401` / `429` on `/auth/login`, `refresh_reused` events (possible token theft),
  `tenant_forbidden`, `tenant_wrong_region`.
* Every response carries `X-Request-ID`; logs include it so a user's report can be traced end to end.

## 7. Incident response (outline)

1. Triage severity (data exposure across tenants = Sev 1).
2. Contain (rotate `QS_JWT_SECRET` to sign everyone out; revoke database credentials; block at the edge).
3. Preserve evidence (audit log is append-only; keep application and access logs).
4. Notify affected customers within contractual and legal timelines (US state breach laws; UK GDPR: 72 hours to
   the ICO for reportable breaches).
5. Post-incident review and a regression test.
