output "workload_identity_provider" {
  description = "Set as the GitHub environment variable GCP_WIF_PROVIDER."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "deploy_service_account" {
  description = "Set as the GitHub environment variable GCP_DEPLOY_SA."
  value       = google_service_account.deploy.email
}
