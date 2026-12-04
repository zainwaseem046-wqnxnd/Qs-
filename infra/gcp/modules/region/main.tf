# One regional QS Intelligence stack (US or UK). Everything holding customer data is pinned to var.gcp_region:
# the database and its backups, Redis, the documents bucket and Secret Manager replicas.

locals {
  name        = "qs-${var.environment}-${var.deployment_region}"
  public_url  = "https://${var.hostname}"
  placeholder = "us-docker.pkg.dev/cloudrun/container/hello" # replaced by the deploy workflow on first release
  labels      = { app = "qs-intelligence", environment = var.environment, region = var.deployment_region }
}

# --- network (Cloud Run reaches Redis over direct VPC egress) -------------------------------------------------
resource "google_compute_network" "vpc" {
  project                 = var.project_id
  name                    = "${local.name}-vpc"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "run" {
  project                  = var.project_id
  name                     = "${local.name}-run"
  region                   = var.gcp_region
  network                  = google_compute_network.vpc.id
  ip_cidr_range            = var.vpc_cidr
  private_ip_google_access = true
}

# --- identities -----------------------------------------------------------------------------------------------
resource "google_service_account" "api" {
  project      = var.project_id
  account_id   = "${local.name}-api"
  display_name = "QS API (${var.environment} ${var.deployment_region})"
}

resource "google_service_account" "web" {
  project      = var.project_id
  account_id   = "${local.name}-web"
  display_name = "QS web (${var.environment} ${var.deployment_region})"
}

resource "google_project_iam_member" "api_sql" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = "serviceAccount:${google_service_account.api.email}"
}

# --- database ---------------------------------------------------------------------------------------------------
resource "google_sql_database_instance" "db" {
  project             = var.project_id
  name                = "${local.name}-pg"
  region              = var.gcp_region
  database_version    = "POSTGRES_16"
  deletion_protection = var.environment == "production"

  settings {
    tier              = var.db_tier
    edition           = "ENTERPRISE"
    availability_type = var.db_high_availability ? "REGIONAL" : "ZONAL"
    user_labels       = local.labels

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      location                       = var.gcp_region # backups stay in the same region / jurisdiction
      transaction_log_retention_days = 7
      backup_retention_settings {
        retained_backups = 35
      }
    }

    ip_configuration {
      ipv4_enabled = true # reached only through the Cloud SQL connector (IAM-authorised); no open networks
      ssl_mode     = "ENCRYPTED_ONLY"
    }

    database_flags {
      name  = "log_min_duration_statement"
      value = "1000"
    }

    insights_config {
      query_insights_enabled = true
    }
  }
}

resource "google_sql_database" "app" {
  project  = var.project_id
  instance = google_sql_database_instance.db.name
  name     = "qs"
}

resource "random_password" "owner" {
  length  = 40
  special = false
}

resource "random_password" "runtime" {
  length  = 40
  special = false
}

# Schema owner (runs migrations and the bootstrap). The RUNTIME role qs_app is created by the bootstrap job
# (python -m app.ops.bootstrap_db), never here, so it can never be given BYPASSRLS.
resource "google_sql_user" "owner" {
  project  = var.project_id
  instance = google_sql_database_instance.db.name
  name     = "qs_owner"
  password = random_password.owner.result
}

locals {
  socket       = "/cloudsql/${google_sql_database_instance.db.connection_name}"
  owner_url    = "postgresql+psycopg://qs_owner:${random_password.owner.result}@/qs?host=${local.socket}"
  runtime_url  = "postgresql+psycopg://qs_app:${random_password.runtime.result}@/qs?host=${local.socket}"
  redis_url    = "redis://:${google_redis_instance.cache.auth_string}@${google_redis_instance.cache.host}:${google_redis_instance.cache.port}/0"
  fernet_key   = replace(replace(random_bytes.fernet.base64, "+", "-"), "/", "_")
}

# --- cache -------------------------------------------------------------------------------------------------------
resource "google_redis_instance" "cache" {
  project            = var.project_id
  name               = "${local.name}-redis"
  region             = var.gcp_region
  tier               = var.redis_tier
  memory_size_gb     = 1
  redis_version      = "REDIS_7_2"
  authorized_network = google_compute_network.vpc.id
  auth_enabled       = true
  labels             = local.labels
}

# --- documents ---------------------------------------------------------------------------------------------------
resource "google_storage_bucket" "documents" {
  project                     = var.project_id
  name                        = "${var.project_id}-${local.name}-documents"
  location                    = upper(var.gcp_region)
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  labels                      = local.labels
  versioning {
    enabled = true
  }
}

resource "google_storage_bucket_iam_member" "api_documents" {
  bucket = google_storage_bucket.documents.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.api.email}"
}

# The API's storage client speaks the S3 API; Cloud Storage serves it at storage.googleapis.com with HMAC keys.
resource "google_storage_hmac_key" "api" {
  project               = var.project_id
  service_account_email = google_service_account.api.email
}

# --- secrets (replicated only within the region) -------------------------------------------------------------------
resource "random_password" "jwt" {
  length  = 64
  special = false
}

resource "random_bytes" "fernet" {
  length = 32
}

locals {
  generated_secrets = {
    "database-url"           = local.runtime_url
    "migration-database-url" = local.owner_url
    "app-db-password"        = random_password.runtime.result
    "redis-url"              = local.redis_url
    "jwt-secret"             = random_password.jwt.result
    "field-encryption-key"   = local.fernet_key
    "s3-access-key-id"       = google_storage_hmac_key.api.access_id
    "s3-secret-access-key"   = google_storage_hmac_key.api.secret
  }
  # Entered by the owner in Secret Manager (never in code, chat or Terraform): the Gmail App Password.
  owner_secrets = ["smtp-password"]
}

resource "google_secret_manager_secret" "generated" {
  for_each  = local.generated_secrets
  project   = var.project_id
  secret_id = "${local.name}-${each.key}"
  labels    = local.labels
  replication {
    user_managed {
      replicas {
        location = var.gcp_region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "generated" {
  for_each    = local.generated_secrets
  secret      = google_secret_manager_secret.generated[each.key].id
  secret_data = each.value
}

resource "google_secret_manager_secret" "owner" {
  for_each  = toset(local.owner_secrets)
  project   = var.project_id
  secret_id = "${local.name}-${each.key}"
  labels    = local.labels
  replication {
    user_managed {
      replicas {
        location = var.gcp_region
      }
    }
  }
}

resource "google_secret_manager_secret_iam_member" "api_generated" {
  for_each  = google_secret_manager_secret.generated
  project   = var.project_id
  secret_id = each.value.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.api.email}"
}

resource "google_secret_manager_secret_iam_member" "api_owner" {
  for_each  = google_secret_manager_secret.owner
  project   = var.project_id
  secret_id = each.value.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.api.email}"
}

# --- container images ------------------------------------------------------------------------------------------------
resource "google_artifact_registry_repository" "images" {
  project       = var.project_id
  location      = var.gcp_region
  repository_id = local.name
  format        = "DOCKER"
  labels        = local.labels
}

# --- API, web and migration job -----------------------------------------------------------------------------------
locals {
  api_env = {
    QS_ENVIRONMENT         = var.environment
    QS_DEPLOYMENT_REGION   = var.deployment_region
    QS_COOKIE_SECURE       = "true"
    QS_PUBLIC_APP_URL      = local.public_url
    QS_CORS_ORIGINS        = jsonencode([local.public_url])
    QS_STORAGE_BACKEND     = "s3"
    QS_S3_BUCKET           = google_storage_bucket.documents.name
    QS_S3_ENDPOINT_URL     = "https://storage.googleapis.com"
    QS_S3_REGION           = "auto"
    QS_EMAIL_BACKEND       = "smtp"
    QS_EMAIL_FROM_ADDRESS  = var.email_from_address
    QS_SMTP_USERNAME       = var.email_from_address
    QS_RATE_LIMIT_ENABLED  = "true"
  }
  api_secret_env = {
    # The API never receives the schema-owner login or the runtime password: only the migration job does.
    QS_DATABASE_URL         = "database-url"
    QS_REDIS_URL            = "redis-url"
    QS_JWT_SECRET           = "jwt-secret"
    QS_FIELD_ENCRYPTION_KEY = "field-encryption-key"
    AWS_ACCESS_KEY_ID       = "s3-access-key-id"
    AWS_SECRET_ACCESS_KEY   = "s3-secret-access-key"
  }
}

resource "google_cloud_run_v2_service" "api" {
  project  = var.project_id
  name     = "${local.name}-api"
  location = var.gcp_region
  ingress  = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  labels   = local.labels

  template {
    service_account = google_service_account.api.email
    scaling {
      min_instance_count = var.min_instances
      max_instance_count = var.max_instances
    }
    vpc_access {
      egress = "PRIVATE_RANGES_ONLY"
      network_interfaces {
        network    = google_compute_network.vpc.id
        subnetwork = google_compute_subnetwork.run.id
      }
    }
    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.db.connection_name]
      }
    }
    containers {
      image = local.placeholder
      ports {
        container_port = 8000
      }
      resources {
        limits = { cpu = "1", memory = "1Gi" }
      }
      dynamic "env" {
        for_each = local.api_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.api_secret_env
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.generated[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
      env {
        name = "QS_SMTP_PASSWORD"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.owner["smtp-password"].secret_id
            version = "latest"
          }
        }
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
      startup_probe {
        http_get {
          path = "/api/v1/health"
        }
        initial_delay_seconds = 2
        period_seconds        = 5
        failure_threshold     = 12
      }
      liveness_probe {
        http_get {
          path = "/api/v1/health"
        }
        period_seconds = 30
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version] # images roll out via the deploy workflow
  }
  depends_on = [google_secret_manager_secret_version.generated, google_project_iam_member.api_sql]
}

resource "google_cloud_run_v2_job" "migrate" {
  project  = var.project_id
  name     = "${local.name}-migrate"
  location = var.gcp_region
  labels   = local.labels

  template {
    task_count = 1
    template {
      service_account = google_service_account.api.email
      max_retries     = 0
      timeout         = "900s"
      volumes {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [google_sql_database_instance.db.connection_name]
        }
      }
      containers {
        image   = local.placeholder
        command = ["sh", "-c", "python -m app.ops.bootstrap_db && alembic upgrade head"]
        env {
          name  = "QS_ENVIRONMENT"
          value = "test" # the job only needs the database settings; the full production guard applies to the API
        }
        env {
          name = "QS_MIGRATION_DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.generated["migration-database-url"].secret_id
              version = "latest"
            }
          }
        }
        env {
          name = "QS_APP_DB_PASSWORD"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.generated["app-db-password"].secret_id
              version = "latest"
            }
          }
        }
        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }
  depends_on = [google_secret_manager_secret_version.generated, google_project_iam_member.api_sql]
}

resource "google_cloud_run_v2_service" "web" {
  project  = var.project_id
  name     = "${local.name}-web"
  location = var.gcp_region
  ingress  = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  labels   = local.labels

  template {
    service_account = google_service_account.web.email
    scaling {
      min_instance_count = var.min_instances
      max_instance_count = var.max_instances
    }
    containers {
      image = local.placeholder
      ports {
        container_port = 3000
      }
      resources {
        limits = { cpu = "1", memory = "512Mi" }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }
}

# Only the load balancer reaches the services (ingress above); allow it to invoke them without user credentials.
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  project  = var.project_id
  location = var.gcp_region
  name     = google_cloud_run_v2_service.api.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service_iam_member" "web_public" {
  project  = var.project_id
  location = var.gcp_region
  name     = google_cloud_run_v2_service.web.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# --- HTTPS load balancer: /api/* -> API, everything else -> web, on one host ----------------------------------------
resource "google_compute_region_network_endpoint_group" "api" {
  project               = var.project_id
  name                  = "${local.name}-api-neg"
  region                = var.gcp_region
  network_endpoint_type = "SERVERLESS"
  cloud_run {
    service = google_cloud_run_v2_service.api.name
  }
}

resource "google_compute_region_network_endpoint_group" "web" {
  project               = var.project_id
  name                  = "${local.name}-web-neg"
  region                = var.gcp_region
  network_endpoint_type = "SERVERLESS"
  cloud_run {
    service = google_cloud_run_v2_service.web.name
  }
}

resource "google_compute_backend_service" "api" {
  project               = var.project_id
  name                  = "${local.name}-api"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTPS"
  backend {
    group = google_compute_region_network_endpoint_group.api.id
  }
}

resource "google_compute_backend_service" "web" {
  project               = var.project_id
  name                  = "${local.name}-web"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTPS"
  backend {
    group = google_compute_region_network_endpoint_group.web.id
  }
}

resource "google_compute_url_map" "https" {
  project         = var.project_id
  name            = "${local.name}-https"
  default_service = google_compute_backend_service.web.id
  host_rule {
    hosts        = [var.hostname]
    path_matcher = "app"
  }
  path_matcher {
    name            = "app"
    default_service = google_compute_backend_service.web.id
    path_rule {
      paths   = ["/api/*"]
      service = google_compute_backend_service.api.id
    }
  }
}

resource "google_compute_managed_ssl_certificate" "cert" {
  project = var.project_id
  name    = "${local.name}-cert"
  managed {
    domains = [var.hostname]
  }
}

resource "google_compute_global_address" "ip" {
  project = var.project_id
  name    = "${local.name}-ip"
}

resource "google_compute_target_https_proxy" "https" {
  project          = var.project_id
  name             = "${local.name}-https"
  url_map          = google_compute_url_map.https.id
  ssl_certificates = [google_compute_managed_ssl_certificate.cert.id]
}

resource "google_compute_global_forwarding_rule" "https" {
  project               = var.project_id
  name                  = "${local.name}-https"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.ip.id
  port_range            = "443"
  target                = google_compute_target_https_proxy.https.id
}

resource "google_compute_url_map" "http_redirect" {
  project = var.project_id
  name    = "${local.name}-http-redirect"
  default_url_redirect {
    https_redirect = true
    strip_query    = false
  }
}

resource "google_compute_target_http_proxy" "http" {
  project = var.project_id
  name    = "${local.name}-http"
  url_map = google_compute_url_map.http_redirect.id
}

resource "google_compute_global_forwarding_rule" "http" {
  project               = var.project_id
  name                  = "${local.name}-http"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.ip.id
  port_range            = "80"
  target                = google_compute_target_http_proxy.http.id
}

# --- monitoring: readiness uptime check with email alert ------------------------------------------------------------
resource "google_monitoring_notification_channel" "email" {
  project      = var.project_id
  display_name = "QS ${var.environment} ${var.deployment_region} alerts"
  type         = "email"
  labels = {
    email_address = var.alert_email
  }
}

resource "google_monitoring_uptime_check_config" "ready" {
  project      = var.project_id
  display_name = "${local.name} readiness"
  timeout      = "10s"
  period       = "300s"
  http_check {
    path         = "/api/v1/health/ready"
    port         = 443
    use_ssl      = true
    validate_ssl = true
  }
  monitored_resource {
    type = "uptime_url"
    labels = {
      project_id = var.project_id
      host       = var.hostname
    }
  }
}

resource "google_monitoring_alert_policy" "ready" {
  project      = var.project_id
  display_name = "${local.name} not ready"
  combiner     = "OR"
  conditions {
    display_name = "Readiness check failing"
    condition_threshold {
      filter          = "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND resource.type=\"uptime_url\" AND metric.label.\"check_id\"=\"${google_monitoring_uptime_check_config.ready.uptime_check_id}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "600s"
      aggregations {
        alignment_period     = "1200s"
        per_series_aligner   = "ALIGN_NEXT_OLDER"
        cross_series_reducer = "REDUCE_COUNT_FALSE"
        group_by_fields      = ["resource.label.*"]
      }
    }
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
}
