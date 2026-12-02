locals {
  tags = merge(var.tags, {
    Environment = var.env
  })
}

data "aws_region" "current" {}

# The default key policy would let only account principals use the key. Services
# that act as their own principal (CloudWatch Logs, S3 server access logging,
# EventBridge -> SSE-KMS SQS) need explicit statements as well.
data "aws_iam_policy_document" "main_key" {
  statement {
    sid    = "EnableRootAccount"
    effect = "Allow"

    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
    }

    actions   = ["kms:*"]
    resources = ["*"]
  }

  statement {
    sid    = "AllowCloudWatchLogs"
    effect = "Allow"

    principals {
      type        = "Service"
      identifiers = ["logs.${data.aws_region.current.region}.amazonaws.com"]
    }

    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:Encrypt",
      "kms:GenerateDataKey*",
      "kms:ReEncrypt*",
    ]
    resources = ["*"]

    condition {
      test     = "ArnLike"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = ["arn:aws:logs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:log-group:*"]
    }
  }

  statement {
    sid    = "AllowS3ServerAccessLogging"
    effect = "Allow"

    principals {
      type        = "Service"
      identifiers = ["logging.s3.amazonaws.com"]
    }

    actions   = ["kms:Decrypt", "kms:DescribeKey", "kms:GenerateDataKey*"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }

  statement {
    sid    = "AllowEventBridgeToSqs"
    effect = "Allow"

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    actions   = ["kms:Decrypt", "kms:GenerateDataKey*"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_kms_key" "main" {
  description             = "Primary ${var.name_prefix} key (${var.env}) for S3, DynamoDB, SQS, logs, and secrets"
  deletion_window_in_days = var.kms_deletion_window_in_days
  enable_key_rotation     = true
  multi_region            = var.env == "prod"
  policy                  = data.aws_iam_policy_document.main_key.json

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
