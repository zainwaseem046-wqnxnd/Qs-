variable "project_id" {
  type = string
}

variable "environment" {
  type = string
}

variable "github_repository" {
  type        = string
  description = "owner/name of the GitHub repository allowed to deploy (keyless, via Workload Identity Federation)."
  default     = "zainwaseem046-wqnxnd/Qs-"
}
