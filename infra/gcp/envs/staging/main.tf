# Staging environment: a US stack and a UK stack in one Google Cloud project.
# Apply manually by an authorised person (see docs/DEPLOYMENT_GCP.md); CI only validates this code.

terraform {
  required_version = ">= 1.9.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0, < 7.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.6, < 4.0"
    }
  }
  # State holds generated secrets: keep the bucket private, versioned, in the US, owner-only access.
  backend "gcs" {
    prefix = "qs/staging"
  }
}

variable "project_id" {
  type        = string
  description = "Google Cloud project ID for staging."
}

variable "domain" {
  type    = string
  default = "digitalqs.com"
}

provider "google" {
  project = var.project_id
}

module "platform" {
  source      = "../../modules/platform"
  project_id  = var.project_id
  environment = "staging"
}

module "us" {
  source               = "../../modules/region"
  project_id           = var.project_id
  environment          = "staging"
  deployment_region    = "us"
  gcp_region           = "us-central1"
  hostname             = "staging-us.${var.domain}"
  db_tier              = "db-custom-1-3840"
  db_high_availability = false
  redis_tier           = "BASIC"
  min_instances        = 0
  vpc_cidr             = "10.10.0.0/24"
  depends_on           = [module.platform]
}

module "uk" {
  source               = "../../modules/region"
  project_id           = var.project_id
  environment          = "staging"
  deployment_region    = "uk"
  gcp_region           = "europe-west2" # London: UK data, backups and secrets stay in the UK
  hostname             = "staging-uk.${var.domain}"
  db_tier              = "db-custom-1-3840"
  db_high_availability = false
  redis_tier           = "BASIC"
  min_instances        = 0
  vpc_cidr             = "10.20.0.0/24"
  depends_on           = [module.platform]
}

output "dns_records" {
  description = "Create these A records at your domain registrar."
  value = {
    (module.us.hostname) = module.us.load_balancer_ip
    (module.uk.hostname) = module.uk.load_balancer_ip
  }
}

output "github_environment_variables" {
  description = "Set these on the GitHub environments staging-us and staging-uk."
  value = {
    GCP_PROJECT      = var.project_id
    GCP_WIF_PROVIDER = module.platform.workload_identity_provider
    GCP_DEPLOY_SA    = module.platform.deploy_service_account
  }
}

output "smtp_password_secrets" {
  description = "Add the Gmail App Password as a new version of each of these secrets (Secret Manager console)."
  value       = [module.us.smtp_password_secret, module.uk.smtp_password_secret]
}
