output "load_balancer_ip" {
  description = "Create a DNS A record: <hostname> -> this address."
  value       = google_compute_global_address.ip.address
}

output "hostname" {
  value = var.hostname
}

output "artifact_registry" {
  value = "${var.gcp_region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "api_service" {
  value = google_cloud_run_v2_service.api.name
}

output "web_service" {
  value = google_cloud_run_v2_service.web.name
}

output "migrate_job" {
  value = google_cloud_run_v2_job.migrate.name
}

output "gcp_region" {
  value = var.gcp_region
}

output "smtp_password_secret" {
  description = "Add the Gmail App Password as a version of this secret in the console (never in code or chat)."
  value       = google_secret_manager_secret.owner["smtp-password"].secret_id
}
