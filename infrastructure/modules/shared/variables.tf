variable "env" {
  description = "Environment name (local or prod)."
  type        = string

  validation {
    condition     = contains(["local", "prod"], var.env)
    error_message = "env must be local or prod."
  }
}

variable "name_prefix" {
  description = "Resource name prefix."
  type        = string
  default     = "rag"
}

variable "kms_deletion_window_in_days" {
  description = "KMS key deletion window."
  type        = number
  default     = 7
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days."
  type        = number
  default     = 90
}

variable "access_log_retention_days" {
  description = "S3 access log retention in days."
  type        = number
  default     = 90
}

variable "worm_retention_days" {
  description = "Object Lock retention for rag-audit in prod."
  type        = number
  default     = 365
}

variable "enforce_vpce" {
  description = "Deny S3 requests that do not arrive through the S3 VPC endpoint."
  type        = bool
  default     = false
}

variable "s3_vpc_endpoint_id" {
  description = "S3 gateway endpoint id used by enforce_vpce. Empty locally."
  type        = string
  default     = ""
}

variable "secrets" {
  description = "Secrets Manager containers to create (short name => description). Values are set out of band."
  type        = map(string)
  default     = {}
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
