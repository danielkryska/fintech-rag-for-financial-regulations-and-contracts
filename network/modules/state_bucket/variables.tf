variable "env" {
  description = "Environment name (local or prod)."
  type        = string

  validation {
    condition     = contains(["local", "prod"], var.env)
    error_message = "env must be local or prod."
  }
}

variable "bucket_name" {
  description = "Terraform state bucket. Globally unique on AWS; arbitrary on MiniStack."
  type        = string
}

variable "kms_alias" {
  description = "Alias for the state bucket key."
  type        = string
}

variable "force_destroy" {
  description = "Delete all state objects when the bucket is destroyed (local only)."
  type        = bool
  default     = false
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
