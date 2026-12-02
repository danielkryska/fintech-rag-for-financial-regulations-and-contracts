locals {
  tags = merge(var.tags, {
    Environment = var.env
  })
}

resource "aws_kms_key" "main" {
  description             = "Primary ${var.name_prefix} key (${var.env}) for S3, DynamoDB, SQS, logs, and secrets"
  deletion_window_in_days = var.kms_deletion_window_in_days
  enable_key_rotation     = true
  multi_region            = var.env == "prod"

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-${var.env}"
  })
}

resource "aws_kms_alias" "main" {
  name          = "alias/${var.name_prefix}-${var.env}"
  target_key_id = aws_kms_key.main.key_id
}

resource "aws_kms_key" "pii" {
  description             = "PII token map key (${var.env})"
  deletion_window_in_days = var.kms_deletion_window_in_days
  enable_key_rotation     = true
  multi_region            = var.env == "prod"

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-map-${var.env}"
  })
}

resource "aws_kms_alias" "pii" {
  name          = "alias/${var.name_prefix}-pii-map-${var.env}"
  target_key_id = aws_kms_key.pii.key_id
}

# Asymmetric signing key for the model store. Local keeps the documented SHA-256
# fallback because MiniStack does not implement KMS Sign.
resource "aws_kms_key" "models" {
  count = var.env == "prod" ? 1 : 0

  description              = "Model manifest signing key (${var.env})"
  deletion_window_in_days  = var.kms_deletion_window_in_days
  key_usage                = "SIGN_VERIFY"
  customer_master_key_spec = "RSA_2048"
  multi_region             = true

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-models-${var.env}"
  })
}

resource "aws_kms_alias" "models" {
  count = var.env == "prod" ? 1 : 0

  name          = "alias/${var.name_prefix}-models-${var.env}"
  target_key_id = aws_kms_key.models[0].key_id
}
