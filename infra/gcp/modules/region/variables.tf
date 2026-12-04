variable "project_id" {
  type        = string
  description = "Google Cloud project for this environment."
}

variable "environment" {
  type        = string
  description = "staging or production."
  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "deployment_region" {
  type        = string
  description = "Application region code: us or uk (QS_DEPLOYMENT_REGION)."
  validation {
    condition     = contains(["us", "uk"], var.deployment_region)
    error_message = "deployment_region must be us or uk."
  }
}

variable "gcp_region" {
  type        = string
  description = "Google Cloud region. Data never leaves it (database, backups, documents, secrets)."
}

variable "hostname" {
  type        = string
  description = "Public host name, e.g. us.digitalqs.com."
}

variable "email_from_address" {
  type    = string
  default = "clearviewqs@gmail.com"
}

variable "alert_email" {
  type        = string
  description = "Where uptime alerts are sent."
  default     = "clearviewqs@gmail.com"
}

variable "db_tier" {
  type        = string
  description = "Cloud SQL machine tier."
  default     = "db-custom-1-3840"
}

variable "db_high_availability" {
  type        = bool
  description = "REGIONAL (standby in a second zone of the same region) when true."
  default     = false
}

variable "redis_tier" {
  type    = string
  default = "BASIC"
}

variable "min_instances" {
  type        = number
  description = "Minimum Cloud Run instances (1+ in production avoids cold starts)."
  default     = 0
}

variable "max_instances" {
  type    = number
  default = 10
}

variable "vpc_cidr" {
  type        = string
  description = "Subnet range for Cloud Run direct VPC egress (to reach Redis)."
  default     = "10.10.0.0/24"
}
