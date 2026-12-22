variable "aws_region" {
  description = "AWS region for all resources."
  type        = string
  default     = "ap-south-1"
}

variable "project" {
  description = "Name prefix for every resource."
  type        = string
  default     = "festival-platform"
}

variable "environment" {
  description = "Environment name."
  type        = string
  default     = "prod"
}

variable "event_name" {
  description = "Event name shown in confirmation emails."
  type        = string
  default     = "Demo Film Festival"
}

variable "categories" {
  description = "Submission categories offered on the public form."
  type        = list(string)
  default     = ["Short Film", "Documentary", "Reel"]
}

variable "max_upload_mb" {
  description = "Maximum video size accepted per submission, in MB."
  type        = number
  default     = 500
}

variable "admin_emails" {
  description = "Emails to create as admins (Cognito emails each a temporary password)."
  type        = list(string)
  default     = []
}

variable "judge_emails" {
  description = "Emails to create as judges."
  type        = list(string)
  default     = []
}

variable "alert_email" {
  description = "Email that receives CloudWatch alarm notifications. Leave empty to skip."
  type        = string
  default     = ""
}

variable "enable_email" {
  description = "Send confirmation emails through SES. Requires a verified sender address."
  type        = bool
  default     = false
}

variable "sender_email" {
  description = "SES-verified sender address (only used when enable_email is true)."
  type        = string
  default     = ""
}

variable "extra_cors_origins" {
  description = "Additional origins allowed to call the API (e.g. local development)."
  type        = list(string)
  default     = ["http://localhost:8080"]
}

variable "log_retention_days" {
  description = "CloudWatch log retention."
  type        = number
  default     = 14
}
