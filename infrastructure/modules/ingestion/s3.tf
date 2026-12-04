locals {
  tags = merge(var.tags, {
    Environment = var.env
  })
}

data "aws_partition" "current" {}
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

resource "aws_s3_bucket" "temp_chunks" {
  bucket = "${var.name_prefix}-temp-chunks-${var.env}"

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-temp-chunks-${var.env}"
  })
}

resource "aws_s3_bucket_versioning" "temp_chunks" {
  bucket = aws_s3_bucket.temp_chunks.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "temp_chunks" {
  bucket = aws_s3_bucket.temp_chunks.id

  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = var.kms_key_arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "temp_chunks" {
  bucket = aws_s3_bucket.temp_chunks.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "temp_chunks" {
  bucket = aws_s3_bucket.temp_chunks.id

  rule {
    id     = "expire-after-one-day"
    status = "Enabled"

    filter {}

    expiration {
      days = 1
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

data "aws_iam_policy_document" "temp_chunks" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.temp_chunks.arn,
      "${aws_s3_bucket.temp_chunks.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  dynamic "statement" {
    for_each = var.enforce_vpce && var.s3_vpc_endpoint_id != "" ? [1] : []

    content {
      sid    = "DenyNonVpceAccess"
      effect = "Deny"

      principals {
        type        = "*"
        identifiers = ["*"]
      }

      actions = ["s3:*"]

      resources = [
        aws_s3_bucket.temp_chunks.arn,
        "${aws_s3_bucket.temp_chunks.arn}/*",
      ]

      condition {
        test     = "StringNotEquals"
        variable = "aws:SourceVpce"
        values   = [var.s3_vpc_endpoint_id]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "temp_chunks" {
  bucket = aws_s3_bucket.temp_chunks.id
  policy = data.aws_iam_policy_document.temp_chunks.json
}

resource "aws_s3_bucket_logging" "temp_chunks" {
  bucket = aws_s3_bucket.temp_chunks.id

  target_bucket = var.access_logs_bucket
  target_prefix = "temp-chunks/"
}

resource "aws_s3_bucket" "processed" {
  bucket              = "${var.name_prefix}-processed-${var.env}"
  object_lock_enabled = true

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-processed-${var.env}"
  })
}

resource "aws_s3_bucket_versioning" "processed" {
  bucket = aws_s3_bucket.processed.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "processed" {
  bucket = aws_s3_bucket.processed.id

  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = var.kms_key_arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "processed" {
  bucket = aws_s3_bucket.processed.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_object_lock_configuration" "processed" {
  bucket = aws_s3_bucket.processed.id

  rule {
    default_retention {
      mode = var.env == "prod" ? "COMPLIANCE" : "GOVERNANCE"
      days = var.env == "prod" ? var.worm_retention_days : 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.processed]
}

resource "aws_s3_bucket_notification" "processed" {
  bucket      = aws_s3_bucket.processed.id
  eventbridge = true
}

data "aws_iam_policy_document" "processed" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.processed.arn,
      "${aws_s3_bucket.processed.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  dynamic "statement" {
    for_each = var.enforce_vpce && var.s3_vpc_endpoint_id != "" ? [1] : []

    content {
      sid    = "DenyNonVpceAccess"
      effect = "Deny"

      principals {
        type        = "*"
        identifiers = ["*"]
      }

      actions = ["s3:*"]

      resources = [
        aws_s3_bucket.processed.arn,
        "${aws_s3_bucket.processed.arn}/*",
      ]

      condition {
        test     = "StringNotEquals"
        variable = "aws:SourceVpce"
        values   = [var.s3_vpc_endpoint_id]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "processed" {
  bucket = aws_s3_bucket.processed.id
  policy = data.aws_iam_policy_document.processed.json
}

resource "aws_s3_bucket_logging" "processed" {
  bucket = aws_s3_bucket.processed.id

  target_bucket = var.access_logs_bucket
  target_prefix = "processed/"
}

resource "aws_s3_bucket" "quarantine" {
  bucket = "${var.name_prefix}-quarantine-${var.env}"

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-quarantine-${var.env}"
  })
}

resource "aws_s3_bucket_versioning" "quarantine" {
  bucket = aws_s3_bucket.quarantine.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "quarantine" {
  bucket = aws_s3_bucket.quarantine.id

  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = var.kms_key_arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "quarantine" {
  bucket = aws_s3_bucket.quarantine.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "quarantine" {
  bucket = aws_s3_bucket.quarantine.id

  rule {
    id     = "expire-after-one-day"
    status = "Enabled"

    filter {}

    expiration {
      days = 1
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

data "aws_iam_policy_document" "quarantine" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.quarantine.arn,
      "${aws_s3_bucket.quarantine.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  dynamic "statement" {
    for_each = var.enforce_vpce && var.s3_vpc_endpoint_id != "" ? [1] : []

    content {
      sid    = "DenyNonVpceAccess"
      effect = "Deny"

      principals {
        type        = "*"
        identifiers = ["*"]
      }

      actions = ["s3:*"]

      resources = [
        aws_s3_bucket.quarantine.arn,
        "${aws_s3_bucket.quarantine.arn}/*",
      ]

      condition {
        test     = "StringNotEquals"
        variable = "aws:SourceVpce"
        values   = [var.s3_vpc_endpoint_id]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "quarantine" {
  bucket = aws_s3_bucket.quarantine.id
  policy = data.aws_iam_policy_document.quarantine.json
}

resource "aws_s3_bucket_logging" "quarantine" {
  bucket = aws_s3_bucket.quarantine.id

  target_bucket = var.access_logs_bucket
  target_prefix = "quarantine/"
}
