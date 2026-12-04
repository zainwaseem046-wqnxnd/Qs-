# Deploying to Google Cloud (digitalqs.com)

Decided: **Google Cloud**, domain **digitalqs.com**. Nothing has been deployed. Every step that creates cloud
resources, spends money or touches a secret is done **by you** (the owner); the deployment pipeline then only
runs when you start it, and production needs your approval in GitHub. You never need to share a password, key or
token with anyone — including Claude.

## What gets created

| | US | UK |
|---|---|---|
| Google Cloud region | `us-central1` (Iowa) | `europe-west2` (London) |
| Production address | `https://us.digitalqs.com` | `https://uk.digitalqs.com` |
| Staging address | `https://staging-us.digitalqs.com` | `https://staging-uk.digitalqs.com` |

Per region: Cloud Run (API, web, migration job), Cloud SQL PostgreSQL 16 (point-in-time recovery, 35 days of
backups **kept in the same region**), Memorystore Redis, a private Cloud Storage bucket for documents (versioned),
Secret Manager secrets **replicated only in that region**, an HTTPS load balancer with a Google-managed
certificate (`/api/*` → API, everything else → web), and an uptime check that emails clearviewqs@gmail.com.
UK data, backups and secrets never leave London.

Code: `infra/gcp/modules/region` (one regional stack), `infra/gcp/modules/platform` (APIs, keyless GitHub
deployment), `infra/gcp/envs/staging` and `infra/gcp/envs/production`.

**Rough monthly cost** (list prices, before tax, light usage — confirm with the Google Cloud pricing calculator):
staging (US + UK) roughly **$200–250**; production (US + UK, high-availability database and Redis, one warm
instance) roughly **$650–800**. Starting with staging only is the cheaper first step.

## Steps for you

1. **Domain.** Make sure you control the DNS for digitalqs.com at your registrar.
2. **Google Cloud.** Create an account with billing, then two projects (e.g. `digitalqs-staging`,
   `digitalqs-prod`; IDs must be unique). Set a **budget alert** on each.
3. **Open Cloud Shell** in the Google Cloud console (it has `gcloud` and Terraform) and clone the repository.
4. **State bucket** (holds Terraform state, which includes generated database passwords — keep it private):
   ```bash
   gcloud storage buckets create gs://<project-id>-tfstate --project <project-id> --location us \
     --uniform-bucket-level-access --public-access-prevention
   gcloud storage buckets update gs://<project-id>-tfstate --versioning
   ```
5. **Create the infrastructure** (review the plan before typing `yes`):
   ```bash
   cd infra/gcp/envs/staging
   terraform init -backend-config="bucket=<project-id>-tfstate"
   terraform apply -var project_id=<project-id>
   ```
   Note the outputs: `dns_records`, `github_environment_variables`, `smtp_password_secrets`.
6. **DNS.** At your registrar create an **A record** for each host in `dns_records`. The certificates are issued
   automatically once DNS points at the load balancer (usually 15–60 minutes).
7. **Email password.** In your Google Account for clearviewqs@gmail.com turn on 2-Step Verification, create an
   **App Password**, and paste it as a **new version** of each secret in `smtp_password_secrets`
   (Secret Manager in the console). Do not put it anywhere else.
8. **GitHub.** Repository → Settings → Environments: create `staging-us` and `staging-uk` (later
   `production-us` and `production-uk` with **Required reviewers = you**). On each, add the variables from
   `github_environment_variables`.
9. **Deploy staging.** Actions → *Deploy (Google Cloud)* → environment `staging`, regions `both`. The run builds
   the images, prepares the database (creates the runtime role so it can never bypass tenant isolation), runs
   migrations, deploys, and waits until `https://staging-us.digitalqs.com/api/v1/health/ready` reports ready.
10. **Production** — only when you are happy with staging: repeat steps 4–8 in `infra/gcp/envs/production`,
    then run the workflow for `production` and approve it in GitHub.

## Safety built in

* The API refuses to start with unsafe settings (development secrets, non-HTTPS addresses, local disk, no Redis,
  database owner credentials, no real email). It never receives the database owner's login — only the migration
  job does.
* Readiness fails (no traffic) if the database schema is behind, Redis is unreachable, or the runtime database role
  could bypass Row-Level Security.
* Deployments are keyless (GitHub ↔ Google Workload Identity Federation, limited to this repository) and the
  deploy identity can only push images and roll out Cloud Run; changing infrastructure stays with you.
* Production database deletion protection is on.

## Not verified yet

Terraform could not be run where this code was written; GitHub CI runs `terraform validate` on every push, and the
first `terraform plan` in Cloud Shell is the next check. Container images are built for the first time by the
deploy workflow. Expect to fix small issues on the first staging run — that is what staging is for.

## Later

* Move email to the domain (e.g. notifications@digitalqs.com via Google Workspace with SPF, DKIM, DMARC) before
  paying customers: Gmail sending is limited to about 500 messages a day (OD-11).
* `digitalqs.com` itself: a sign-in page that sends people to the US or UK site.
