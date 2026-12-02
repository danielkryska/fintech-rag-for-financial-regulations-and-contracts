variable "env" {
  description = "Environment name (the v1 environment is local)."
  type        = string
  default     = "local"

  validation {
    condition     = contains(["local", "prod"], var.env)
    error_message = "env must be local or prod."
  }
}

variable "region" {
  description = "AWS region."
  type        = string
  default     = "eu-central-1"
}

variable "use_localstack" {
  description = "Point the AWS provider at the MiniStack emulator."
  type        = bool
  default     = true
}

variable "localstack_endpoint" {
  description = "MiniStack endpoint."
  type        = string
  default     = "http://localhost:4566"
}

variable "state_bucket" {
  description = "Terraform state bucket created by the network root."
  type        = string
  default     = "rag-tfstate-local"
}

variable "kms_deletion_window_in_days" {
  description = "KMS key deletion window."
  type        = number
  default     = 7
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days."
  type        = number
  default     = 7
}

variable "access_log_retention_days" {
  description = "S3 access log retention in days."
  type        = number
  default     = 7
}

variable "worm_retention_days" {
  description = "Object Lock retention for rag-audit."
  type        = number
  default     = 1
}

variable "enforce_vpce" {
  description = "Deny S3 requests that do not arrive through the S3 VPC endpoint."
  type        = bool
  default     = false
}

variable "secrets" {
  description = "Secrets Manager containers to create (short name => description)."
  type        = map(string)
  default     = {}
}

variable "cors_allow_origin" {
  description = "Browser origin allowed by the files API CORS configuration."
  type        = string
  default     = "http://localhost:5173"
}
