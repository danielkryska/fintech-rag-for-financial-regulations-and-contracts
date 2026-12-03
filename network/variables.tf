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

variable "state_bucket_name" {
  description = "Terraform state bucket."
  type        = string
  default     = "rag-tfstate-local"
}

variable "state_kms_alias" {
  description = "Alias for the state bucket key."
  type        = string
  default     = "alias/rag-tfstate-local"
}

variable "vpc_cidr" {
  description = "VPC CIDR block."
  type        = string
  default     = "10.40.0.0/16"
}

variable "availability_zones" {
  description = "One private AZ per entry. Local uses one, prod uses three."
  type        = list(string)
}

variable "app_subnet_cidrs" {
  description = "Application subnet CIDRs, one per AZ."
  type        = list(string)

  validation {
    condition     = length(var.app_subnet_cidrs) == length(var.availability_zones)
    error_message = "app_subnet_cidrs must have one entry per availability zone."
  }
}

variable "data_subnet_cidrs" {
  description = "Data subnet CIDRs, one per AZ."
  type        = list(string)

  validation {
    condition     = length(var.data_subnet_cidrs) == length(var.availability_zones)
    error_message = "data_subnet_cidrs must have one entry per availability zone."
  }
}

variable "endpoint_subnet_cidrs" {
  description = "VPC endpoint subnet CIDRs, one per AZ."
  type        = list(string)

  validation {
    condition     = length(var.endpoint_subnet_cidrs) == length(var.availability_zones)
    error_message = "endpoint_subnet_cidrs must have one entry per availability zone."
  }
}

variable "enable_gateway_endpoints" {
  description = "Create the S3 and DynamoDB gateway endpoints."
  type        = bool
  default     = true
}

variable "enable_interface_endpoints" {
  description = "Create interface endpoints. Disabled locally because MiniStack does not route traffic."
  type        = bool
  default     = false
}

variable "interface_endpoint_services" {
  description = "Interface endpoint service suffixes from SECURITY.md."
  type        = list(string)
  default = [
    "sqs",
    "kms",
    "secretsmanager",
    "sts",
    "logs",
    "monitoring",
    "events",
    "lambda",
    "execute-api",
    "ecr.api",
    "ecr.dkr",
    "ecs",
    "ecs-agent",
    "ecs-telemetry",
    "bedrock-runtime",
    "bedrock-agent-runtime",
    "sagemaker.runtime",
  ]
}

variable "endpoint_client_security_group_ids" {
  description = "Application security groups allowed to reach the interface endpoints on 443."
  type        = list(string)
  default     = []
}

variable "enable_flow_logs" {
  description = "Send VPC flow logs to a KMS-encrypted CloudWatch log group. MiniStack does not implement flow logs."
  type        = bool
  default     = false
}

variable "flow_log_retention_days" {
  description = "Flow log retention in days."
  type        = number
  default     = 90
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default = {
    Project   = "rag"
    ManagedBy = "terraform"
  }
}
