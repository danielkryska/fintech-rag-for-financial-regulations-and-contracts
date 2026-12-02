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

variable "kms_key_arn" {
  description = "Shared KMS key for the access-log group."
  type        = string
}

variable "permission_boundary_arn" {
  description = "Permission boundary applied to every role in this module."
  type        = string
}

variable "log_retention_days" {
  description = "CloudWatch retention for JSON access logs."
  type        = number
  default     = 90
}

variable "cors_allow_origin" {
  description = "Browser origin allowed by CORS (the Vite dev server locally)."
  type        = string
  default     = "http://localhost:5173"
}

variable "local_throttle_rate_limit" {
  description = "Steady-state request rate per second in local."
  type        = number
  default     = 100
}

variable "local_throttle_burst_limit" {
  description = "Burst request limit in local."
  type        = number
  default     = 200
}

variable "prod_throttle_rate_limit" {
  description = "Steady-state request rate per second in prod (drawing: 10,000 rps)."
  type        = number
  default     = 10000
}

variable "prod_throttle_burst_limit" {
  description = "Burst request limit in prod."
  type        = number
  default     = 20000
}

variable "vpc_endpoint_ids" {
  description = "execute-api VPC endpoint ids used by the PRIVATE endpoint in prod."
  type        = list(string)
  default     = []
}

variable "authorizer_id" {
  description = "Optional REQUEST authorizer id. Step 6 creates the Lambda; step 9 wires it. Health stays unauthenticated."
  type        = string
  default     = null
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
